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
        sender.send(address, &payload, flags, None).await.unwrap()
    };
    let receive = async {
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
                ReceiverEvent::Received { paths, .. } => return paths,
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
