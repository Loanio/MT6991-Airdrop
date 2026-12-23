//! Exercises both directions against the independent OPAirDrop protocol implementation.

use std::io::{self, Read, Write};
use std::net::{Ipv6Addr, SocketAddr, SocketAddrV6, TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use opairdrop_airdrop::{Client, Item, Sender as OpaSender, TransferId};
use opairdrop_airdrop::server::{Receiver as OpaReceiver, Server, Upload};
use opairdrop_airdrop::payload::{Ask, AskAnswer, DiscoverAnswer};
use opairdrop_cpio::{Entry, Format, dvzip};
use owly_airdrop::driver::{
    receiver::{Options, Receiver, ReceiverEvent},
    sender::{Payload, Sender},
    tls::{self, Identity},
};
use owly_airdrop::proto::{
    mdns::SUPPORTS_DVZIP,
    messages::Offer,
    receiver::Config as ReceiveConfig,
    sender::{Config as SendConfig, Outcome},
};

const DEADLINE: Duration = Duration::from_secs(20);

/// Produces a deterministic file that exercises multiple compressed blocks.
fn contents() -> Vec<u8> {
    let mut state = 0x83b7_5a21u32;
    (0..65_536).map(|_| {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        state as u8
    }).collect()
}

/// Connects to an Owly receiver with an OPAirDrop client.
fn connect(address: SocketAddrV6) -> rustls::StreamOwned<rustls::ClientConnection, TcpStream> {
    let socket = TcpStream::connect_timeout(&SocketAddr::V6(address), DEADLINE).unwrap();
    socket.set_read_timeout(Some(DEADLINE)).unwrap();
    socket.set_write_timeout(Some(DEADLINE)).unwrap();
    let connection = rustls::ClientConnection::new(tls::client_config(None).unwrap(), tls::server_name()).unwrap();
    rustls::StreamOwned::new(connection, socket)
}

/// Sends a real OPAirDrop archive over the OPAirDrop HTTP client.
fn opa_send(address: SocketAddrV6, dvzip_enabled: bool) {
    let sender = OpaSender::new("OPAirDrop", "Test device", "012345abcdef");
    let mut discovery = Client::new(connect(address), format!("[{}]:{}", address.ip(), address.port()));
    assert_eq!(discovery.discover(&sender).unwrap().computer_name, "PLC110");
    drop(discovery);

    let id = TransferId::from_bytes16(&[7; 16]);
    let data = contents();
    let files = [Item::new("probe.bin").with_size(data.len() as u64)];
    let archive = opairdrop_cpio::to_vec(&[Entry::file("./probe.bin", data)], Format::Odc).unwrap();
    let (content_type, encoded) = if dvzip_enabled {
        let mut encoder = dvzip::Encoder::new(Vec::new());
        encoder.write_all(&archive).unwrap();
        encoder.finish().unwrap();
        ("application/x-dvzip", encoder.into_inner())
    } else {
        let mut encoder = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
        encoder.write_all(&archive).unwrap();
        ("application/x-cpio", encoder.finish().unwrap())
    };
    let mut transfer = Client::new(connect(address), format!("[{}]:{}", address.ip(), address.port()));
    assert_eq!(transfer.ask(&sender, &id, &files, &[]).unwrap().computer_name, "PLC110");
    transfer.upload_with_content_type(&id, files[0].size.unwrap(), content_type, |out| {
        out.write_all(&encoded)
    }).unwrap();
}

/// Verifies an OPAirDrop sender against the Owly receiver, including extracted bytes.
async fn opa_to_owly(dvzip_enabled: bool) {
    let _ = rustls::crypto::ring::default_provider().install_default();
    let inbox = tempfile::tempdir().unwrap();
    let identity = Identity::generate().unwrap();
    let (receiver, mut events) = Receiver::bind(
        SocketAddrV6::new(Ipv6Addr::LOCALHOST, 0, 0, 0),
        &identity,
        Options::new(ReceiveConfig::new("PLC110"), inbox.path().to_owned()),
    ).await.unwrap();
    let address = receiver.local_addr().unwrap();
    let server = tokio::spawn(receiver.run());
    let client = tokio::task::spawn_blocking(move || opa_send(address, dvzip_enabled));
    let paths = tokio::time::timeout(DEADLINE, async {
        let mut last_progress = 0;
        loop {
            match events.recv().await.expect("receiver remains available") {
                ReceiverEvent::Discovered { .. } => {}
                ReceiverEvent::Request(request) => {
                    let Offer::Files(files) = &request.ask.offer else { panic!("expected files") };
                    assert_eq!(files.len(), 1);
                    assert_eq!(files[0].name, "probe.bin");
                    assert_eq!(files[0].size, Some(contents().len() as u64));
                    request.accept();
                }
                ReceiverEvent::Progress { received, total, .. } => {
                    assert_eq!(total, contents().len() as u64);
                    assert!(received >= last_progress && received <= total);
                    last_progress = received;
                }
                ReceiverEvent::Received { paths, .. } => {
                    assert!(last_progress > 0);
                    break paths;
                }
                ReceiverEvent::Failed { reason, .. } => panic!("receive failed: {reason}"),
                other => panic!("unexpected event: {other:?}"),
            }
        }
    }).await.expect("transfer completed before deadline");
    client.await.unwrap();
    server.abort();
    assert_eq!(paths.len(), 1);
    assert_eq!(std::fs::read(&paths[0]).unwrap(), contents());
}

/// Allows the OPAirDrop server's input and output to share a TLS connection.
#[derive(Clone)]
struct SharedTls(Arc<Mutex<rustls::StreamOwned<rustls::ServerConnection, TcpStream>>>);

impl Read for SharedTls {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        self.0.lock().unwrap().read(out)
    }
}

impl Write for SharedTls {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        self.0.lock().unwrap().write(data)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.0.lock().unwrap().flush()
    }
}

/// Records what the independent receiver saw on each connection.
#[derive(Default)]
struct Observed {
    discoveries: usize,
    offers: Vec<Ask>,
    uploads: Vec<Vec<Entry>>,
}

/// An OPAirDrop receiver that records offers and decodes the uploaded archive.
#[derive(Clone)]
struct Recorder(Arc<Mutex<Observed>>);

impl OpaReceiver for Recorder {
    fn discover(&mut self) -> DiscoverAnswer {
        self.0.lock().unwrap().discoveries += 1;
        DiscoverAnswer::new("OPAirDrop")
    }

    fn answers_ask_early(&self) -> bool { false }

    fn saw_ask(&mut self, offer: &Ask) {
        self.0.lock().unwrap().offers.push(offer.clone());
    }

    fn ask(&mut self, _offer: Option<&Ask>) -> AskAnswer {
        AskAnswer::new("OPAirDrop", "Test device")
    }

    fn upload(&mut self, body: &mut dyn Read, upload: &Upload<'_>) -> io::Result<()> {
        if upload.matches_offer != Some(true) {
            return Err(io::Error::other("upload does not match the offer"));
        }
        let mut decoder: Box<dyn Read + '_> = match upload.content_type {
            "application/x-cpio" => Box::new(flate2::read::GzDecoder::new(body)),
            "application/x-dvzip" => Box::new(dvzip::Decoder::new(body)),
            other => return Err(io::Error::other(format!("unexpected content type {other}"))),
        };
        let mut archive = Vec::new();
        decoder.by_ref().take(1 << 20).read_to_end(&mut archive)?;
        let entries = opairdrop_cpio::read(&archive).map_err(|error| io::Error::other(format!("{error:?}")))?;
        self.0.lock().unwrap().uploads.push(entries);
        Ok(())
    }
}

/// Serves a bounded number of independent OPAirDrop TLS connections.
fn opa_serve(listener: TcpListener, identity: Identity, recorder: Recorder) {
    listener.set_nonblocking(true).unwrap();
    let deadline = Instant::now() + DEADLINE;
    let mut count = 0;
    while count < 2 {
        let socket = match listener.accept() {
            Ok((socket, _)) => socket,
            Err(error) if error.kind() == io::ErrorKind::WouldBlock && Instant::now() < deadline => {
                std::thread::sleep(Duration::from_millis(10));
                continue;
            }
            Err(error) => panic!("accept: {error}"),
        };
        socket.set_read_timeout(Some(DEADLINE)).unwrap();
        socket.set_write_timeout(Some(DEADLINE)).unwrap();
        let tls = rustls::ServerConnection::new(tls::server_config(&identity).unwrap()).unwrap();
        let mut input = SharedTls(Arc::new(Mutex::new(rustls::StreamOwned::new(tls, socket))));
        let mut output = input.clone();
        let mut server = Server::new(recorder.clone());
        server.serve(&mut input, &mut output).unwrap();
        count += 1;
    }
}

/// Verifies the Owly sender against the independent OPAirDrop receiver.
async fn owly_to_opa(dvzip_enabled: bool) {
    let _ = rustls::crypto::ring::default_provider().install_default();
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("probe.bin");
    std::fs::write(&path, contents()).unwrap();
    let identity = Identity::generate().unwrap();
    let listener = TcpListener::bind((Ipv6Addr::LOCALHOST, 0)).unwrap();
    let SocketAddr::V6(address) = listener.local_addr().unwrap() else { panic!("IPv6 required") };
    let observed = Arc::new(Mutex::new(Observed::default()));
    let recorder = Recorder(observed.clone());
    let server = std::thread::spawn(move || opa_serve(listener, identity, recorder));
    let sender = Sender::new(SendConfig::new("PLC110", "abcdef012345")).unwrap();
    let receiver = sender.discover(address).await.unwrap().expect("discovery succeeds");
    assert_eq!(receiver.computer_name, "OPAirDrop");
    let flags = if dvzip_enabled { SUPPORTS_DVZIP } else { 0 };
    let outcome = sender.send(address, &Payload::Files(vec![path]), flags, None).await.unwrap();
    assert_eq!(outcome, Outcome::Delivered);
    tokio::task::spawn_blocking(move || server.join().unwrap()).await.unwrap();
    let state = observed.lock().unwrap();
    assert_eq!(state.discoveries, 1);
    assert_eq!(state.offers.len(), 1);
    assert_eq!(state.offers[0].files[0].name, "probe.bin");
    assert_eq!(state.uploads.len(), 1);
    assert_eq!(state.uploads[0].len(), 1);
    assert_eq!(state.uploads[0][0].data, contents());
}

#[tokio::test(flavor = "multi_thread")]
async fn opa_sends_gzip() { opa_to_owly(false).await; }

#[tokio::test(flavor = "multi_thread")]
async fn opa_sends_dvzip() { opa_to_owly(true).await; }

#[tokio::test(flavor = "multi_thread")]
async fn owly_sends_gzip() { owly_to_opa(false).await; }

#[tokio::test(flavor = "multi_thread")]
async fn owly_sends_dvzip() { owly_to_opa(true).await; }


/// Verifies that independently decoded archives preserve a 32 MiB file in both formats.
#[test]
fn opa_decodes_large_owly_archives() {
    use owly_airdrop::driver::sender::prepare;
    use owly_airdrop::proto::archive::compress::Compressor;

    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("large.bin");
    let data = contents().repeat(512);
    assert_eq!(data.len(), 32 * 1024 * 1024);
    std::fs::write(&path, &data).unwrap();

    for compressor in [Compressor::Gzip, Compressor::DvZip] {
        let (offer, archive, _) = prepare(std::slice::from_ref(&path), compressor).unwrap();
        let Offer::Files(files) = offer else { panic!("expected a file offer") };
        assert_eq!(files[0].size, Some(data.len() as u64));
        let mut decoder: Box<dyn Read> = match compressor {
            Compressor::Gzip => Box::new(flate2::read::GzDecoder::new(archive)),
            Compressor::DvZip => Box::new(dvzip::Decoder::new(archive)),
        };
        let mut decoded = Vec::new();
        decoder.read_to_end(&mut decoded).unwrap();
        let entries = opairdrop_cpio::read(&decoded).unwrap();
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].data, data);
    }
}
