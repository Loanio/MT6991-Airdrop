//! Exercises the receiver with independently encoded Mac-shaped HTTP/TLS requests.

#[path = "support/native_fixtures.rs"]
mod fixtures;

use std::io::{Read, Write};
use std::net::{Ipv6Addr, SocketAddr, SocketAddrV6, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use owly_airdrop::driver::{
    receiver::{Options, Receiver, ReceiverEvent},
    tls::{self, Identity},
};
use owly_airdrop::proto::{messages::Offer, receiver::Config};

const TRANSFER_ID: &str = "11111111-1111-4111-8111-111111111111";
static NEXT_DIRECTORY: AtomicU64 = AtomicU64::new(0);

/// A temporary inbox removed after the test.
struct Inbox(PathBuf);

impl Inbox {
    /// Creates an isolated directory for one receiver.
    fn new() -> Self {
        let time = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let serial = NEXT_DIRECTORY.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!("plc110-native-{}-{time}-{serial}", std::process::id()));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
}

impl Drop for Inbox {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

type NativeTls = rustls::StreamOwned<rustls::ClientConnection, TcpStream>;

/// Opens a separate TLS connection for each conversation.
fn connect(address: SocketAddrV6) -> NativeTls {
    let socket = TcpStream::connect_timeout(&SocketAddr::V6(address), Duration::from_secs(10)).unwrap();
    socket.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    socket.set_write_timeout(Some(Duration::from_secs(10))).unwrap();
    let connection = rustls::ClientConnection::new(tls::client_config(None).unwrap(), tls::server_name()).unwrap();
    rustls::StreamOwned::new(connection, socket)
}

/// Writes an HTTP request without using the AirDrop sender's encoder.
fn request(stream: &mut impl Write, address: SocketAddrV6, path: &str, content_type: &str, extra: &str, body: &[u8]) {
    write!(stream, "POST {path} HTTP/1.1\r\nHost: [{}]:{}\r\nUser-Agent: AirDrop/1.0\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: keep-alive\r\n{extra}\r\n", address.ip(), address.port(), body.len()).unwrap();
    stream.write_all(body).unwrap();
    stream.flush().unwrap();
}

/// Reads a bounded HTTP response and its declared body.
fn reply(stream: &mut impl Read) -> (u16, Vec<u8>) {
    let mut head = Vec::new();
    while !head.ends_with(b"\r\n\r\n") {
        let mut byte = [0];
        stream.read_exact(&mut byte).unwrap();
        head.push(byte[0]);
        assert!(head.len() <= 16_384);
    }
    let head = String::from_utf8(head).unwrap();
    let status = head.lines().next().unwrap().split_whitespace().nth(1).unwrap().parse().unwrap();
    if status == 401 {
        assert_eq!(head.lines().next(), Some("HTTP/1.1 401 Unauthorized"));
        assert!(head.lines().any(|line| line == "Connection: close"));
    }
    let length = head.lines().find_map(|line| line.strip_prefix("Content-Length: "))
        .unwrap().parse::<usize>().unwrap();
    assert!(length <= 1 << 20);
    let mut body = vec![0; length];
    stream.read_exact(&mut body).unwrap();
    (status, body)
}

/// Sends independent binary plists and a gzip-wrapped newc archive over TLS.
fn native_sender(address: SocketAddrV6, accept: bool) {
    let mut discovery = connect(address);
    request(&mut discovery, address, "/Discover", "application/octet-stream", "", fixtures::DISCOVER);
    let (status, body) = reply(&mut discovery);
    assert_eq!(status, 200);
    assert!(body.starts_with(b"bplist00"));
    let discovery_plist = owly_airdrop::proto::plist::from_bytes(
        &body, &owly_airdrop::proto::plist::Limits::default(),
    ).unwrap();
    assert_eq!(
        discovery_plist.as_dict().unwrap().get("IsAirDropable"),
        Some(&owly_airdrop::proto::plist::Value::Bool(true)),
    );
    drop(discovery);

    let mut transfer = connect(address);
    request(&mut transfer, address, "/Ask", "application/octet-stream", "", fixtures::ASK);
    let (status, body) = reply(&mut transfer);
    if !accept {
        assert_eq!(status, 401);
        return;
    }
    assert_eq!(status, 200);
    assert!(body.starts_with(b"bplist00"));
    let extra = format!("TransferID: {TRANSFER_ID}\r\nTotalBytes: 65536\r\n");
    request(&mut transfer, address, "/Upload", "application/x-cpio", &extra, fixtures::UPLOAD);
    assert_eq!(reply(&mut transfer).0, 200);
}

/// Checks the receiver against an independent sender and a user decision.
async fn exercise_native_sender(accept: bool) {
    let _ = rustls::crypto::ring::default_provider().install_default();
    let inbox = Inbox::new();
    let identity = Identity::generate().unwrap();
    let mut config = Config::new("PLC110");
    config.ask_timeout = Duration::from_secs(10);
    let (receiver, mut events) = Receiver::bind(
        SocketAddrV6::new(Ipv6Addr::LOCALHOST, 0, 0, 0),
        &identity,
        Options::new(config, inbox.0.clone()),
    ).await.unwrap();
    let address = receiver.local_addr().unwrap();
    let server = tokio::spawn(receiver.run());
    let client = std::thread::spawn(move || native_sender(address, accept));

    let mut last_progress = 0;
    let received = tokio::time::timeout(Duration::from_secs(30), async {
        loop {
            match events.recv().await.expect("receiver remains available") {
                ReceiverEvent::Discovered { request, .. } => {
                    assert_eq!(request.sender_computer_name.as_deref(), Some("Mac mini"));
                }
                ReceiverEvent::Request(request) => {
                    assert_eq!(request.ask.sender_computer_name, "Mac mini");
                    assert_eq!(request.ask.transfer_id.as_deref(), Some(TRANSFER_ID));
                    match &request.ask.offer {
                        Offer::Files(files) => {
                            assert_eq!(files.len(), 1);
                            assert_eq!(files[0].name, "probe.bin");
                            assert_eq!(files[0].size, Some(65_536));
                        }
                        other => panic!("unexpected offer: {other:?}"),
                    }
                    if accept {
                        request.accept();
                    } else {
                        request.decline();
                        return None;
                    }
                }
                ReceiverEvent::Progress { received, total, .. } => {
                    assert_eq!(total, 65_536);
                    assert!(received >= last_progress && received <= total);
                    last_progress = received;
                }
                ReceiverEvent::Received { paths, .. } => {
                    assert!(last_progress > 0);
                    return Some(paths);
                }
                ReceiverEvent::Failed { reason, .. } => panic!("receiver failed: {reason}"),
                other => panic!("unexpected receiver event: {other:?}"),
            }
        }
    }).await.expect("receiver finishes within the deadline");

    tokio::task::spawn_blocking(move || client.join().unwrap()).await.unwrap();
    server.abort();
    if accept {
        let paths = received.unwrap();
        assert_eq!(paths.len(), 1);
        assert!(paths[0].starts_with(&inbox.0));
        let expected: Vec<u8> = (0..=255).cycle().take(65_536).collect();
        assert_eq!(std::fs::read(&paths[0]).unwrap(), expected);
    } else {
        assert!(received.is_none());
        assert_eq!(std::fs::read_dir(&inbox.0).unwrap().count(), 0);
    }
}

#[tokio::test]
async fn accepts_native_sender_archive() {
    exercise_native_sender(true).await;
}

#[tokio::test]
async fn declines_native_sender_without_creating_files() {
    exercise_native_sender(false).await;
}
