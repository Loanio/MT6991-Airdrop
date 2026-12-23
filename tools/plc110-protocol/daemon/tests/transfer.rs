//! End-to-end HTTP/TLS transfer tests using the same sender and receiver as PLC110.

use std::net::{Ipv6Addr, SocketAddrV6};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use owly_airdrop::driver::{
    receiver::{Options, Receiver, ReceiverEvent},
    sender::{Payload, Sender},
    tls::Identity,
};
use owly_airdrop::proto::{
    mdns::SUPPORTS_DVZIP,
    messages::Offer,
    receiver::Config as ReceiveConfig,
    sender::{Config as SendConfig, Outcome},
};

static NEXT_DIRECTORY: AtomicU64 = AtomicU64::new(0);

/// A private test directory removed when the test finishes.
struct TestDirectory(PathBuf);

impl TestDirectory {
    /// Creates a unique directory for one transfer.
    fn new() -> Self {
        let time = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let serial = NEXT_DIRECTORY.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!("plc110-transfer-{}-{time}-{serial}", std::process::id()));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
}

impl Drop for TestDirectory {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// Exercises discovery, the user decision and a 64 KiB file through the real TLS drivers.
async fn exercise_file_transfer(flags: u32, accept: bool) {
    let _ = rustls::crypto::ring::default_provider().install_default();
    let directory = TestDirectory::new();
    let source = directory.0.join("probe.bin");
    let inbox = directory.0.join("inbox");
    std::fs::create_dir(&inbox).unwrap();

    // A deterministic, poorly compressible payload exercises archive streaming.
    let mut state = 0x8a5c_712du32;
    let bytes: Vec<u8> = (0..65_536).map(|_| {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        state as u8
    }).collect();
    std::fs::write(&source, &bytes).unwrap();

    let identity = Identity::generate().unwrap();
    let mut receive_config = ReceiveConfig::new("PLC110 test receiver");
    receive_config.model_name = "OnePlus Ace 5 Ultra".into();
    receive_config.ask_timeout = Duration::from_secs(10);
    let (receiver, mut events) = Receiver::bind(
        SocketAddrV6::new(Ipv6Addr::LOCALHOST, 0, 0, 0),
        &identity,
        Options::new(receive_config, inbox.clone()),
    ).await.unwrap();
    let address = receiver.local_addr().unwrap();
    let server = tokio::spawn(receiver.run());

    let mut send_config = SendConfig::new("PLC110 test sender", "504c43313130");
    send_config.ask_timeout = Duration::from_secs(10);
    let sender = Sender::new(send_config).unwrap();
    let payload = Payload::Files(vec![source]);
    let send = async {
        let discovered = sender.discover(address).await.unwrap().expect("receiver is discoverable");
        assert_eq!(discovered.computer_name, "PLC110 test receiver");
        assert_eq!(discovered.model_name.as_deref(), Some("OnePlus Ace 5 Ultra"));
        sender.send_from_discovery(address, &payload, flags, None, std::time::Instant::now()).await.unwrap()
    };
    let receive = async {
        let mut last_progress = 0;
        loop {
            match events.recv().await.expect("receiver remains available") {
                ReceiverEvent::Discovered { .. } => {}
                ReceiverEvent::Request(request) => {
                    match &request.ask.offer {
                        Offer::Files(files) => {
                            assert_eq!(files.len(), 1);
                            assert_eq!(files[0].name, "probe.bin");
                        }
                        other => panic!("unexpected offer: {other:?}"),
                    }
                    assert!(request.ask.transfer_id.is_some());
                    if accept {
                        request.accept();
                    } else {
                        request.decline();
                        return Vec::new();
                    }
                }
                ReceiverEvent::Progress { received, total, .. } => {
                    assert_eq!(total, 65_536);
                    assert!(received >= last_progress && received <= total);
                    last_progress = received;
                }
                ReceiverEvent::Received { paths, .. } => {
                    assert!(last_progress > 0);
                    return paths;
                }
                ReceiverEvent::Failed { reason, .. } => panic!("receiver failed: {reason}"),
                other => panic!("unexpected receiver event: {other:?}"),
            }
        }
    };
    let (outcome, paths) = tokio::time::timeout(Duration::from_secs(30), async {
        tokio::join!(send, receive)
    }).await.expect("transfer finishes within the test deadline");
    server.abort();

    if accept {
        assert_eq!(outcome, Outcome::Delivered);
        assert_eq!(paths.len(), 1);
        assert!(paths[0].starts_with(&inbox));
        assert_eq!(std::fs::read(&paths[0]).unwrap(), bytes);
    } else {
        assert_eq!(outcome, Outcome::Declined);
        assert!(paths.is_empty());
        assert_eq!(std::fs::read_dir(inbox).unwrap().count(), 0);
    }
}

#[tokio::test]
async fn receives_gzip_file() {
    exercise_file_transfer(0, true).await;
}

#[tokio::test]
async fn receives_dvzip_file() {
    exercise_file_transfer(SUPPORTS_DVZIP, true).await;
}

#[tokio::test]
async fn declines_file_without_creating_an_inbox_entry() {
    exercise_file_transfer(0, false).await;
}

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::Arc;
use owly_airdrop::driver::tls;

// Independent HTTP/TLS peer for wire-format checks.
type TlsStream = rustls::StreamOwned<rustls::ServerConnection, TcpStream>;

/// Accepts a TLS connection with bounded reads and writes.
fn accept_tls(listener: &TcpListener, config: Arc<rustls::ServerConfig>) -> TlsStream {
    let (socket, _) = listener.accept().unwrap();
    socket.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    socket.set_write_timeout(Some(Duration::from_secs(10))).unwrap();
    rustls::StreamOwned::new(rustls::ServerConnection::new(config).unwrap(), socket)
}

/// Reads one HTTP request using its declared length.
fn read_request(stream: &mut impl Read) -> (String, Vec<u8>) {
    let mut head = Vec::new();
    while !head.ends_with(b"\r\n\r\n") {
        let mut byte = [0];
        stream.read_exact(&mut byte).unwrap();
        head.push(byte[0]);
        assert!(head.len() <= 16_384, "HTTP head is too large");
    }
    let head = String::from_utf8(head).unwrap();
    let length = head.lines().find_map(|line| line.strip_prefix("Content-Length: "))
        .expect("request declares its body length").parse::<usize>().unwrap();
    assert!(length <= 1 << 20, "test request is too large");
    let mut body = vec![0; length];
    stream.read_exact(&mut body).unwrap();
    (head, body)
}

/// Sends a complete HTTP response on the current connection.
fn respond(stream: &mut impl Write, body: &[u8]) {
    write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n", body.len()).unwrap();
    stream.write_all(body).unwrap();
    stream.flush().unwrap();
}

/// Checks the request line and destination authority independently of the AirDrop parser.
fn check_head(head: &str, path: &str, address: SocketAddrV6) {
    assert_eq!(head.lines().next(), Some(format!("POST {path} HTTP/1.1").as_str()));
    let host = format!("Host: [{}]:{}", address.ip(), address.port());
    assert_eq!(head.lines().filter(|line| line.starts_with("Host: ")).collect::<Vec<_>>(), [host.as_str()]);
}

#[tokio::test]
async fn sender_emits_native_http_fields() {
    let _ = rustls::crypto::ring::default_provider().install_default();
    let directory = TestDirectory::new();
    let source = directory.0.join("probe.bin");
    std::fs::write(&source, [0x5a; 64]).unwrap();

    let identity = Identity::generate().unwrap();
    let client_identity = Identity::generate().unwrap();
    let client_certificate = client_identity.certificate_der().to_vec();
    let config = tls::server_config(&identity).unwrap();
    let listener = TcpListener::bind((Ipv6Addr::LOCALHOST, 0)).unwrap();
    let SocketAddr::V6(address) = listener.local_addr().unwrap() else { panic!("IPv6 listener required") };
    let server = std::thread::spawn(move || {
        // A binary plist generated independently with Python's plistlib.
        let reply: &[u8] = &[
            0x62, 0x70, 0x6c, 0x69, 0x73, 0x74, 0x30, 0x30, 0xd2, 0x01, 0x02, 0x03, 0x04, 0x5f, 0x10, 0x14,
            0x52, 0x65, 0x63, 0x65, 0x69, 0x76, 0x65, 0x72, 0x43, 0x6f, 0x6d, 0x70, 0x75, 0x74, 0x65, 0x72,
            0x4e, 0x61, 0x6d, 0x65, 0x5f, 0x10, 0x11, 0x52, 0x65, 0x63, 0x65, 0x69, 0x76, 0x65, 0x72, 0x4d,
            0x6f, 0x64, 0x65, 0x6c, 0x4e, 0x61, 0x6d, 0x65, 0x5d, 0x54, 0x65, 0x73, 0x74, 0x20, 0x72, 0x65,
            0x63, 0x65, 0x69, 0x76, 0x65, 0x72, 0x56, 0x69, 0x50, 0x68, 0x6f, 0x6e, 0x65, 0x08, 0x0d, 0x24,
            0x38, 0x46, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x05, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x4d,
        ];
        let mut discovery = accept_tls(&listener, config.clone());
        let (head, body) = read_request(&mut discovery);
        check_head(&head, "/Discover", address);
        assert!(discovery.conn.peer_certificates().is_none());
        assert!(body.starts_with(b"bplist00"));
        for field in ["SenderComputerName", "SenderModelName", "SenderID", "PLC110", "OnePlus Ace 5 Ultra", "504c43313130"] {
            assert!(body.windows(field.len()).any(|bytes| bytes == field.as_bytes()), "missing {field}");
        }
        respond(&mut discovery, reply);
        drop(discovery);

        let mut refreshed = accept_tls(&listener, config.clone());
        let (head, _) = read_request(&mut refreshed);
        check_head(&head, "/Discover", address);
        assert!(refreshed.conn.peer_certificates().is_none());
        respond(&mut refreshed, reply);
        drop(refreshed);

        let mut transfer = accept_tls(&listener, config);
        let (head, _) = read_request(&mut transfer);
        check_head(&head, "/Ask", address);
        let certificates = transfer.conn.peer_certificates().expect("transfer presents a client certificate");
        assert_eq!(certificates[0].as_ref(), client_certificate.as_slice());
        respond(&mut transfer, reply);
        let (head, body) = read_request(&mut transfer);
        check_head(&head, "/Upload", address);
        assert!(head.lines().any(|line| line == "TotalBytes: 64"));
        assert!(head.lines().any(|line| line.starts_with("TransferID: ")));
        assert!(!body.is_empty());
        respond(&mut transfer, b"");
    });

    let mut config = SendConfig::new("PLC110", "504c43313130");
    config.model_name = "OnePlus Ace 5 Ultra".into();
    let discovery = Sender::new(config.clone()).unwrap();
    let sender = Sender::with_client_identity(config, Some(&client_identity)).unwrap();
    let result = tokio::time::timeout(Duration::from_secs(30), async {
        let discovered = discovery.discover(address).await.unwrap().unwrap();
        assert_eq!(discovered.computer_name, "Test receiver");
        sender.send_from_discovery(
            address, &Payload::Files(vec![source]), 0, None,
            std::time::Instant::now() - Duration::from_secs(4),
        ).await.unwrap()
    }).await.expect("wire test finishes");
    server.join().unwrap();
    assert_eq!(result, Outcome::Delivered);
}
