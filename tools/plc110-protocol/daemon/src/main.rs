use std::collections::{HashMap, HashSet, VecDeque};
use std::io;
use std::net::SocketAddrV6;
use std::os::fd::{FromRawFd, OwnedFd};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use owly_airdrop::driver::{
    mdns::{Mdns, Registration},
    receiver::{Options, Receiver, ReceiverEvent, Request},
    sender::{Event as SendEvent, Payload, Sender},
    tls::Identity,
};
use owly_airdrop::proto::{
    mdns::{BrowseEvent, Burst, Service},
    messages::Offer,
    receiver::Config as ReceiveConfig,
    sender::{Config as SendConfig, Outcome},
};
use owly_awdl::{Channel, Config, MacAddr, PeerInfo, Presence, RadioConstraints, TxRate};
use owly_radio::native::Native;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{UnixListener, UnixStream};
use tokio::sync::{broadcast, mpsc, watch};
use tokio::task::JoinHandle;

mod monitor_health;
use monitor_health::MonitorHealth;

const STATE: &str = "/data/adb/owly/plc110-state";
const ENABLED: &str = "/data/adb/owly/plc110-enabled";
const APP_UID: &str = "/data/adb/owly/plc110-app-uid";
const INBOX: &str = "/storage/emulated/0/Download/Owly";
const OUTGOING: &str = "/data/user/0/com.owly.android/cache/outgoing";
const SESSION_SCRIPT: &str = "/data/adb/o13/bin/plc110-session.sh";
const SOCKET: &[u8] = b"owly-android";
/// Reads the current WonderTap interface state without changing the device.
fn monitor_is_up() -> bool {
    std::fs::read_to_string("/sys/class/net/wondertap0/operstate")
        .is_ok_and(|state| state.trim() == "up")
}

/// Returns whether a monitor outage may restart the session now.
///
/// An active AirDrop exchange can continue to receive frames through the native
/// radio while the monitor netdev briefly reports DOWN. Tearing down the session
/// in that window discards the pending Ask or an in-flight upload.
fn monitor_recovery_allowed(pending: usize, receiving: usize, sends: usize) -> bool {
    pending == 0 && receiving == 0 && sends == 0
}

/// Formats the SHA-256 fingerprint of the certificate used by the AirDrop listener.
fn certificate_fingerprint(der: &[u8]) -> String {
    Sha256::digest(der).iter().map(|byte| format!("{byte:02X}")).collect()
}

/// Derives a locally administered unicast AWDL address from the persistent device identity.
fn awdl_address(der: &[u8]) -> MacAddr {
    let digest = Sha256::digest(der);
    let mut address = [0u8; 6];
    address.copy_from_slice(&digest[..6]);
    address[0] = (address[0] & 0xfc) | 0x02;
    MacAddr(address)
}

/// Advances the 16-bit AWDL service update index, keeping zero reserved.
fn next_service_index(previous: u16) -> u16 {
    previous.wrapping_add(1).max(1)
}

/// Persists a new service update index whenever the radio session starts.
fn service_index(dir: &Path) -> io::Result<u16> {
    let path = dir.join("service-update-index");
    let previous = match std::fs::read_to_string(&path) {
        Ok(value) => value.trim().parse::<u16>().unwrap_or(0),
        Err(error) if error.kind() == io::ErrorKind::NotFound => 0,
        Err(error) => return Err(error),
    };
    let next = next_service_index(previous);
    let temporary = dir.join("service-update-index.tmp");
    std::fs::write(&temporary, next.to_string())?;
    std::fs::rename(temporary, path)?;
    Ok(next)
}

/// Derives the stable DNS-SD instance and sender ID from the certificate fingerprint.
fn service_id(fingerprint: &str) -> String {
    fingerprint.chars().take(12).collect::<String>().to_ascii_lowercase()
}

/// Builds a sender configuration tied to the advertised device identity.
fn sender_config(identity: &Identity) -> SendConfig {
    let id = service_id(&certificate_fingerprint(identity.certificate_der()));
    let mut config = SendConfig::new("PLC110", id);
    config.model_name = "OnePlus Ace 5 Ultra".into();
    config
}

/// Configures the PLC110 radio for scheduled unicast copies.
///
/// @param address The local AWDL address.
/// @param channel The active radio channel.
/// @return The radio configuration for the PLC110.
fn radio_config(address: MacAddr, channel: u8) -> Config {
    let radio = RadioConstraints { channel: Channel(channel), presence: Presence::Fixed };
    let mut config = Config::new(address, "PLC110", radio);
    // Fixed-channel hardware retries can outlive the peer's availability slot.
    // The driver schedules independent copies while the peer is present.
    config.no_ack = true;
    // Use HT only when the peer advertises the requested MCS and guard interval.
    config.rate = TxRate::Ht { mcs: 7, sgi: true };
    config.rssi_threshold = None;
    config.neighbour_echo = false;
    config
}

/// Creates an anonymous TLS 1.2 sender for discovery and file transfers.
///
/// @param identity The persistent identity used to name the advertised service.
/// @return The sender or a TLS configuration error.
fn outbound_sender(identity: &Identity) -> io::Result<Sender> {
    let mut config = sender_config(identity);
    // Allow the receiver five minutes to decide on the offer.
    config.ask_timeout = Duration::from_secs(300);
    Sender::with_tls12(config)
}

/// The maximum age of a confirmed receiver endpoint.
const PEER_EXPIRY: Duration = Duration::from_secs(45);

/// Reports whether a confirmed endpoint is still current.
fn endpoint_current(seen: Instant, now: Instant) -> bool {
    now.saturating_duration_since(seen) < PEER_EXPIRY
}

/// Returns whether a peer discovery probe can start after the retry and refusal cooldowns.
fn discovery_due(last_attempt: Option<Instant>, now: Instant, in_flight: bool, refused_at: Option<Instant>) -> bool {
    !in_flight
        && last_attempt.is_none_or(|last| now.saturating_duration_since(last) >= Duration::from_secs(10))
        && refused_at.is_none_or(|at| now.saturating_duration_since(at) >= Duration::from_secs(15))
}

/// Classifies a failed discovery without discarding a recently verified peer on packet loss.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DiscoveryFailure {
    Refused,
    NotAirDrop,
    Transient,
}

/// Distinguishes explicit rejection from a transport failure that can be retried later.
fn discovery_failure<T>(result: &io::Result<Option<T>>) -> Option<DiscoveryFailure> {
    match result {
        Ok(Some(_)) => None,
        Ok(None) => Some(DiscoveryFailure::NotAirDrop),
        Err(error) if error.kind() == io::ErrorKind::ConnectionRefused => Some(DiscoveryFailure::Refused),
        Err(_) => Some(DiscoveryFailure::Transient),
    }
}

/// Selects a preferred AWDL social channel from the connected Wi-Fi band.
fn channel_for_wifi_frequency(frequency: Option<u32>) -> u8 {
    match frequency {
        Some(5000..5700) => 6,
        _ => 149,
    }
}

/// Selects the next AWDL social channel while discovery has no live peer.
fn next_scan_channel(current: u8, preferred: u8) -> u8 {
    let order = match preferred {
        44 => [44, 6, 149],
        6 => [6, 149, 44],
        _ => [149, 44, 6],
    };
    let index = order.iter().position(|channel| *channel == current).unwrap_or(2);
    order[(index + 1) % order.len()]
}

/// Listening time on each social channel during discovery.
const SCAN_DWELL: Duration = Duration::from_secs(20);

/// Reports whether discovery has had its full listening period on this channel.
fn scan_dwell_complete(since: Option<Instant>, now: Instant) -> bool {
    since.is_some_and(|at| now.saturating_duration_since(at) >= SCAN_DWELL)
}

/// Allows a newly seen endpoint one probe while the scan is draining.
fn scan_allows_probe(draining: bool, previously_probed: bool) -> bool {
    !draining || !previously_probed
}

/// Keeps a scan on a channel while a confirmed peer or transfer is active.
fn scan_protected(discovering: bool, displayed: usize, inbound: usize,
                  sends: usize, pending: usize, receiving: usize) -> bool {
    (discovering && displayed > 0) || inbound > 0 || sends > 0 || pending > 0 || receiving > 0
}

/// Builds the Android receive prompt payload for an active AirDrop request.
fn incoming_event(id: u64, sender: Option<&str>, model: Option<&str>, files: Vec<String>,
                  urls: Vec<String>, total: u64) -> Value {
    json!({"ev":"incoming","id":id,"from":sender,"model":model,
        "files":files,"urls":urls,"total":total})
}

/// Returns whether another discovery probe may use the radio.
///
/// @param discovering Whether discovery is enabled.
/// @param sends Number of active transfers.
/// @param probes Number of active discovery probes.
fn probe_allowed(discovering: bool, sends: usize, probes: usize) -> bool {
    discovering && sends == 0 && probes == 0
}

/// Returns whether a probe result belongs to the active radio interface.
///
/// @param index The interface index used by the probe.
/// @param current The active interface index, if any.
fn probe_current(index: u32, current: Option<u32>) -> bool {
    current == Some(index)
}

/// Returns whether a share sheet can start another scan after the previous one.
fn restart_share_scan(share_scan: bool, available: bool, remaining: u8) -> bool {
    share_scan && available && remaining == 0
}

/// Limits background channel scans to one per BLE wake interval.
fn ble_wake_due(last: Option<Instant>, now: Instant) -> bool {
    last.is_none_or(|at| now.duration_since(at) >= Duration::from_secs(90))
}

/// Parses the connected Wi-Fi frequency reported by iw.
fn wifi_frequency_from_output(output: &str) -> Option<u32> {
    output
        .lines()
        .find_map(|line| line.trim().strip_prefix("freq:")?.trim().parse::<u32>().ok())
}

/// Reads the connected Wi-Fi frequency. Unknown or disconnected Wi-Fi selects channel 149.
fn configured_channel() -> u8 {
    let frequency = Command::new("iw")
        .args(["dev", "wlan0", "link"])
        .output()
        .ok()
        .filter(|output| output.status.success())
        .and_then(|output| wifi_frequency_from_output(&String::from_utf8_lossy(&output.stdout)));
    let channel = channel_for_wifi_frequency(frequency);
    eprintln!(
        "PLC110 Wi-Fi frequency {} MHz selects radio channel {channel}",
        frequency.map_or_else(|| "unknown".into(), |value| value.to_string())
    );
    channel
}

/// A running send and the frontend request that owns it.
struct ActiveSend {
    request_id: String,
    task: JoinHandle<()>,
}

/// An empty identifier supports older local clients.
fn same_request(active: &str, requested: &str) -> bool {
    requested.is_empty() || active == requested
}

/// Retains recent terminal results so a resumed frontend can reconcile its transfers.
#[derive(Clone, Default)]
struct CompletedTransfers(Arc<Mutex<VecDeque<(String, Value)>>>);

impl CompletedTransfers {
    /// Stores a result under its frontend request identifier, keeping the cache bounded.
    fn remember(&self, id: &str, event: &Value) {
        if id.is_empty() { return; }
        let mut entries = self.0.lock().unwrap();
        entries.retain(|(key, _)| key != id);
        if entries.len() >= 64 { entries.pop_front(); }
        entries.push_back((id.to_owned(), event.clone()));
    }

    /// Returns a result only for the requested transfer.
    fn get(&self, id: &str) -> Option<Value> {
        self.0.lock().unwrap().iter().find(|(key, _)| key == id).map(|(_, event)| event.clone())
    }
}

/// Associates a transfer event with the frontend request that started it.
fn transfer_event(id: &str, mut event: Value) -> Value {
    if !id.is_empty() { event["request_id"] = json!(id); }
    event
}

/// Retains and publishes a terminal transfer result.
fn finish_transfer(events: &broadcast::Sender<Value>, completed: &CompletedTransfers, id: &str, event: Value) {
    let event = transfer_event(id, event);
    completed.remember(id, &event);
    emit(events, event);
}

/// Reports progress at most twice per second while preserving the final byte count.
fn report_progress(last: &mut Option<Instant>, now: Instant, sent: u64, total: u64) -> bool {
    if sent == total || last.is_none_or(|at| now.saturating_duration_since(at) >= Duration::from_millis(500)) {
        *last = Some(now);
        true
    } else {
        false
    }
}

fn emit(events: &broadcast::Sender<Value>, event: Value) {
    let _ = events.send(event);
}

fn listener() -> io::Result<UnixListener> {
    // Android's LocalSocket uses the Linux abstract Unix socket namespace.
    let fd = unsafe { libc::socket(libc::AF_UNIX, libc::SOCK_STREAM | libc::SOCK_CLOEXEC | libc::SOCK_NONBLOCK, 0) };
    if fd < 0 { return Err(io::Error::last_os_error()); }
    let fd = unsafe { OwnedFd::from_raw_fd(fd) };
    let mut address: libc::sockaddr_un = unsafe { std::mem::zeroed() };
    address.sun_family = libc::AF_UNIX as libc::sa_family_t;
    for (dst, src) in address.sun_path[1..].iter_mut().zip(SOCKET) { *dst = *src as libc::c_char; }
    let len = (std::mem::size_of::<libc::sa_family_t>() + 1 + SOCKET.len()) as libc::socklen_t;
    let result = unsafe { libc::bind(std::os::fd::AsRawFd::as_raw_fd(&fd), &address as *const _ as *const libc::sockaddr, len) };
    if result != 0 { return Err(io::Error::last_os_error()); }
    if unsafe { libc::listen(std::os::fd::AsRawFd::as_raw_fd(&fd), 8) } != 0 {
        return Err(io::Error::last_os_error());
    }
    UnixListener::from_std(std::os::unix::net::UnixListener::from(fd))
}

fn authorized(stream: &UnixStream) -> bool {
    let Ok(cred) = stream.peer_cred() else { return false; };
    if cred.uid() == 0 { return true; }
    let Ok(raw) = std::fs::read_to_string(APP_UID) else { return false; };
    raw.split_whitespace().filter_map(|value| value.parse::<u32>().ok()).any(|uid| uid == cred.uid())
}

async fn serve_client(stream: UnixStream, commands: mpsc::Sender<Value>, events: broadcast::Sender<Value>) {
    let (read, mut write) = stream.into_split();
    let mut lines = BufReader::new(read).lines();
    let mut updates = events.subscribe();
    loop {
        tokio::select! {
            line = lines.next_line() => match line {
                Ok(Some(line)) if line.len() <= 65536 => {
                    if let Ok(command) = serde_json::from_str(&line) {
                        if commands.send(command).await.is_err() { break; }
                    }
                }
                _ => break,
            },
            update = updates.recv() => match update {
                Ok(event) => {
                    let mut line = event.to_string();
                    line.push('\n');
                    if write.write_all(line.as_bytes()).await.is_err() { break; }
                }
                Err(broadcast::error::RecvError::Lagged(skipped)) => {
                    eprintln!("PLC110 client skipped {skipped} stale events");
                    // Ask the frontend to reconcile terminal results by request identifier.
                    if write.write_all(b"{\"ev\":\"resync\"}\n").await.is_err() { break; }
                }
                Err(broadcast::error::RecvError::Closed) => break,
            },
        }
    }
}

fn script(action: &str, channel: Option<u8>, address: Option<MacAddr>) -> io::Result<()> {
    let mut command = Command::new("sh");
    command.arg(SESSION_SCRIPT).arg(action);
    if let Some(channel) = channel {
        command.env("PLC110_RADIO_CHANNEL", channel.to_string());
    }
    if let Some(address) = address {
        command.env("PLC110_AWDL_ADDRESS", address.to_string());
    }
    let result = command.status()?;
    if result.success() {
        Ok(())
    } else if result.code() == Some(78) {
        Err(io::Error::new(io::ErrorKind::Unsupported, format!("session {action}: {result}")))
    } else {
        Err(io::Error::other(format!("session {action}: {result}")))
    }
}

/// Prevents repeated radio setup after a failure until AirDrop is disabled.
#[derive(Default)]
struct RadioStartGate {
    blocked: bool,
}

impl RadioStartGate {
    /// Clear the failure when the user disables AirDrop.
    fn observe_enabled(&mut self, enabled: bool) {
        if !enabled {
            self.blocked = false;
        }
    }

    /// Record a failed radio session.
    fn block(&mut self) {
        self.blocked = true;
    }

    /// Report whether a new session may start.
    fn allows_start(&self) -> bool {
        !self.blocked
    }
}

/// Reports whether the radio configuration requires intervention before another attempt.
fn is_radio_configuration_error(error: &(dyn std::error::Error + 'static)) -> bool {
    error.downcast_ref::<io::Error>().is_some_and(|error| error.kind() == io::ErrorKind::Unsupported)
}

/// Checks that the requested link-layer address is pinned on the AWDL interface.
fn neighbor_is_permanent(output: &str, host: &str) -> bool {
    let fields: Vec<_> = output.split_whitespace().collect();
    fields.windows(2).any(|pair| pair[0] == "lladdr" && pair[1].eq_ignore_ascii_case(host))
        && fields.iter().any(|field| field.eq_ignore_ascii_case("PERMANENT"))
}

/// Checks the project-owned AWDL neighbor without replacing a valid entry.
///
/// @param mac The peer's AWDL address.
/// @return Whether the permanent neighbor matches the peer.
fn neighbor_present(mac: MacAddr) -> bool {
    let address = mac.link_local().to_string();
    let host = mac.to_string();
    Command::new("ip").args([
        "-6", "neigh", "show", "to", address.as_str(), "dev", "awdl0",
    ]).output().is_ok_and(|output| {
        output.status.success() && neighbor_is_permanent(&String::from_utf8_lossy(&output.stdout), &host)
    })
}

/// Installs and verifies the project-owned AWDL neighbor entry.
fn ensure_neighbor(mac: MacAddr, recent: &mut HashMap<MacAddr, (Instant, bool)>) -> bool {
    if let Some((at, valid)) = recent.get(&mac) {
        if at.elapsed() < Duration::from_secs(15) { return *valid; }
    }
    let address = mac.link_local().to_string();
    let host = mac.to_string();
    let installed = Command::new("ip").args([
        "-6", "neigh", "replace", address.as_str(), "lladdr", host.as_str(), "nud", "permanent", "dev", "awdl0",
    ]).status().is_ok_and(|status| status.success());
    let verified = installed && neighbor_present(mac);
    recent.insert(mac, (Instant::now(), verified));
    if verified { eprintln!("PLC110 neighbor {address} -> {host} permanent"); }
    else { eprintln!("PLC110 neighbor {address} -> {host} could not be verified"); }
    verified
}

/// Stops sessions after sustained cellular transport failures, including during channel scans.
struct CellularGuard {
    failures: u8,
    check: Option<JoinHandle<bool>>,
    next_check: Instant,
}

impl Default for CellularGuard {
    fn default() -> Self {
        Self { failures: 0, check: None, next_check: Instant::now() + Duration::from_secs(10) }
    }
}

impl CellularGuard {
    /// Record a transport check and report whether the failure threshold was reached.
    fn observe(&mut self, ready: bool) -> bool {
        self.failures = if ready { 0 } else { self.failures.saturating_add(1) };
        self.failures >= 3
    }

    /// Poll a bounded background check without blocking protocol processing.
    async fn failed(&mut self) -> bool {
        if self.check.as_ref().is_some_and(|check| check.is_finished()) {
            let check = self.check.take().expect("completed cellular check");
            let ready = check.await.unwrap_or(false);
            self.next_check = Instant::now() + Duration::from_secs(10);
            if self.observe(ready) {
                return true;
            }
        }
        if self.check.is_none() && Instant::now() >= self.next_check {
            self.check = Some(tokio::task::spawn_blocking(check_cellular_transport));
        }
        false
    }
}

/// Check the transport in a bounded worker without blocking protocol processing.
fn check_cellular_transport() -> bool {
    Command::new("timeout")
        .args(["8", "sh", "/data/adb/o13/bin/plc110-cellular-health.sh"])
        .status()
        .is_ok_and(|status| status.success())
}

struct Session {
    channel: u8,
    native: Native,
    registration: Registration,
    peers: watch::Receiver<Vec<PeerInfo>>,
    receiver: JoinHandle<()>,
    forwarding: JoinHandle<()>,
    browse: Option<JoinHandle<()>>,
    internal: mpsc::Sender<Internal>,
}

impl Session {
    async fn start(internal: mpsc::Sender<Internal>, channel: u8) -> Result<Self, Box<dyn std::error::Error>> {
        eprintln!("PLC110 session starting on channel {channel}");
        let identity = Identity::load_or_generate(Path::new(STATE))?;
        let address = awdl_address(identity.certificate_der());
        if let Err(error) = script("prepare", Some(channel), Some(address)) {
            if !is_radio_configuration_error(&error) {
                let _ = script("down", None, None);
            }
            return Err(error.into());
        }
        let result = Self::open(internal, channel, identity, address).await;
        if result.is_err() { let _ = script("down", None, None); }
        if result.is_ok() { eprintln!("PLC110 session ready"); }
        result
    }

    async fn open(
        internal: mpsc::Sender<Internal>,
        channel: u8,
        identity: Identity,
        address: MacAddr,
    ) -> Result<Self, Box<dyn std::error::Error>> {
        let addr: MacAddr = std::fs::read_to_string("/sys/class/net/wondertap0/address")?.trim().parse()?;
        if addr != address {
            return Err(io::Error::other(format!("WonderTap address {addr} differs from {address}")).into());
        }
        let mut config = radio_config(addr, channel);
        config.service_update_index = service_index(Path::new(STATE))?;
        let fingerprint = certificate_fingerprint(identity.certificate_der());
        let id = service_id(&fingerprint);
        let service = Service {
            instance: id.clone(), host: format!("plc110-{id}"),
            port: 8771, addr: addr.link_local(), flags: 0x089,
            certificate_hash: Some(fingerprint),
            model: Some("OnePlus Ace 5 Ultra".into()),
        };
        config.service_responses = service.awdl_responses();
        let (peers, peer_rx) = watch::channel(Vec::new());
        let native = Native::start("wondertap0", "awdl0", config, peers)?;
        let index = native.index;
        let opened = async {
            script("network", None, None)?;
            std::fs::create_dir_all(INBOX)?;
            let mut config = ReceiveConfig::new("PLC110");
            config.model_name = "OnePlus Ace 5 Ultra".into();
            let socket = SocketAddrV6::new(addr.link_local(), 8771, 0, index);
            let (receiver, mut events) = Receiver::bind(socket, &identity, Options::new(config, INBOX.into())).await?;
            let registration = Mdns::new(index).with_burst(Some(Burst {
                count: 4, interval: Duration::from_millis(100), pause: Duration::from_secs(1),
            })).register(service).await?;
            let receiver_task = tokio::spawn(receiver.run());
            let receive_internal = internal.clone();
            let forwarding = tokio::spawn(async move {
                while let Some(event) = events.recv().await {
                    if receive_internal.send(Internal::Receive(event)).await.is_err() { break; }
                }
            });
            Ok::<_, Box<dyn std::error::Error>>((registration, receiver_task, forwarding))
        }.await;
        match opened {
            Ok((registration, receiver, forwarding)) => Ok(Session {
                channel, native, registration: registration, peers: peer_rx, receiver, forwarding, browse: None, internal,
            }),
            Err(error) => { native.stop(); Err(error) }
        }
    }

    async fn set_browse(&mut self, active: bool) {
        if active && self.browse.is_none() {
            // Reuse the responder's socket to receive unicast queries and replies.
            let mut browse = self.registration.browse();
            let internal = self.internal.clone();
            self.browse = Some(tokio::spawn(async move {
                while let Some(event) = browse.events.recv().await {
                    let update = match event {
                        BrowseEvent::Found(found) => {
                            let Some(mac) = MacAddr::from_link_local(found.addr) else { continue; };
                            if mac.is_multicast() || found.port == 0 { continue; }
                            Internal::ServiceFound(found.instance, mac, found.port, found.flags)
                        }
                        BrowseEvent::Lost(instance) => Internal::ServiceLost(instance),
                    };
                    if internal.send(update).await.is_err() { break; }
                }
            }));
        } else if !active {
            if let Some(task) = self.browse.take() { task.abort(); }
        }
    }

    fn stop(mut self) {
        eprintln!("PLC110 session stopping");
        if let Some(task) = self.browse.take() { task.abort(); }
        self.receiver.abort();
        self.forwarding.abort();
        drop(self.registration);
        self.native.stop();
        let _ = script("down", None, None);
    }
}

enum Internal {
    Receive(ReceiverEvent),
    Found(u32, String, u16, String, String),
    ServiceFound(String, MacAddr, u16, u32),
    ServiceLost(String),
    DiscoveryRefused(u32, MacAddr, u16),
    DiscoveryFailed(u32, MacAddr, u16),
    Finished(String, String),
}

fn status(active: bool, error: &str) -> Value {
    json!({"ev":"status","state":if active {"on"} else if error.is_empty() {"off"} else {"failed"},
        "name":"PLC110","version":"plc110-protocol-1","error":error,"oshare":0,
        "module":true,"module_state":"on","coex":{"available":false,"wanted":false,"active":false}})
}

fn inbox() -> Value {
    let mut files = Vec::new();
    if let Ok(entries) = std::fs::read_dir(INBOX) {
        for entry in entries.flatten() {
            if let Ok(meta) = entry.metadata() {
                if !meta.is_file() { continue; }
                let modified = meta.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                    .map_or(0, |d| d.as_millis() as u64);
                files.push(json!({"name":entry.file_name().to_string_lossy(),"size":meta.len(),"modified":modified}));
            }
        }
    }
    json!({"ev":"inbox","files":files})
}

fn send_peers(events: &broadcast::Sender<Value>, peers: &HashMap<String, (Value, Instant)>, discovering: bool) {
    let list: Vec<_> = if discovering { peers.values().map(|(p, _)| p.clone()).collect() } else { Vec::new() };
    emit(events, json!({"ev":"peers","peers":list}));
}

/// Resolves a shared file and confines it to the canonical outgoing cache directory.
fn canonical_outgoing_file(path: &Path, outgoing: &Path) -> Result<PathBuf, String> {
    let canonical_outgoing = outgoing
        .canonicalize()
        .map_err(|error| format!("outgoing directory {}: canonicalize failed: {error}", outgoing.display()))?;
    let canonical = path
        .canonicalize()
        .map_err(|error| format!("canonicalize failed: {error}"))?;
    if !canonical.starts_with(&canonical_outgoing) {
        return Err(format!(
            "path resolves outside {}: {}",
            outgoing.display(),
            canonical.display()
        ));
    }
    Ok(canonical)
}

fn valid_payload(command: &Value) -> Result<Payload, String> {
    let paths = command["paths"].as_array().cloned().unwrap_or_default();
    let urls = command["urls"].as_array().cloned().unwrap_or_default();
    if !paths.is_empty() && urls.is_empty() {
        let mut files = Vec::new();
        for (index, value) in paths.iter().enumerate() {
            let raw = value.as_str().ok_or_else(|| format!("path[{index}] is not a string"))?;
            let path = PathBuf::from(raw);
            let canonical = canonical_outgoing_file(&path, Path::new(OUTGOING))
                .map_err(|reason| format!("path[{index}] {raw}: {reason}"))?;
            eprintln!("PLC110 send path[{index}] raw={raw} canonical={}", canonical.display());
            if !canonical.is_file() {
                return Err(format!("path[{index}] {raw} is not a regular file: {}", canonical.display()));
            }
            files.push(canonical);
        }
        Ok(Payload::Files(files))
    } else if paths.is_empty() && !urls.is_empty() {
        let mut result = Vec::new();
        for (index, value) in urls.iter().enumerate() {
            let url = value.as_str().ok_or_else(|| format!("url[{index}] is not a string"))?;
            if !url.starts_with("https://") && !url.starts_with("http://") {
                return Err(format!("url[{index}] is not http(s): {url}"));
            }
            result.push(url.to_string());
        }
        Ok(Payload::Urls(result))
    } else {
        Err(format!("expected files or URLs, got {} path(s) and {} URL(s)", paths.len(), urls.len()))
    }
}

/// Waits for the radio to report the selected peer as valid.
async fn wait_for_peer(mut peers: watch::Receiver<Vec<PeerInfo>>, mac: MacAddr) -> bool {
    loop {
        if peers.borrow_and_update().iter().any(|peer| peer.mac == mac) { return true; }
        if peers.changed().await.is_err() { return false; }
    }
}

/// A confirmed receiver endpoint and its last advertised capabilities.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct PeerEndpoint {
    /// TCP port used by the confirmed receiver.
    port: u16,
    /// Capabilities are unknown until the matching mDNS service is resolved.
    flags: Option<u32>,
}

/// Returns the advertised capabilities for the exact receiver endpoint.
fn receiver_flags(services: &HashMap<String, (MacAddr, u16, u32)>, mac: MacAddr, port: u16) -> Option<u32> {
    services.values().find_map(|&(candidate, candidate_port, flags)|
        (candidate == mac && candidate_port == port).then_some(flags)
    )
}

/// Records a confirmed endpoint, retaining capabilities when browsing has stopped.
fn remember_endpoint(endpoints: &mut HashMap<String, PeerEndpoint>,
                     services: &HashMap<String, (MacAddr, u16, u32)>, mac: &str, port: u16) {
    let flags = mac.parse::<MacAddr>().ok().and_then(|address| receiver_flags(services, address, port))
        .or_else(|| endpoints.get(mac).filter(|endpoint| endpoint.port == port).and_then(|endpoint| endpoint.flags));
    endpoints.insert(mac.to_owned(), PeerEndpoint { port, flags });
}

/// Removes a receiver only when the failed probe matches its current endpoint.
///
/// @param peers The displayed receivers.
/// @param endpoints The confirmed receiver endpoints.
/// @param mac The receiver whose probe failed.
/// @param port The probed TCP port.
/// @return Whether the displayed receiver was removed.
fn forget_endpoint(peers: &mut HashMap<String, (Value, Instant)>,
                   endpoints: &mut HashMap<String, PeerEndpoint>, mac: MacAddr, port: u16) -> bool {
    let key = mac.to_string();
    if endpoints.get(&key).is_none_or(|endpoint| endpoint.port != port) { return false; }
    endpoints.remove(&key);
    peers.remove(&key).is_some()
}

/// Updates capabilities when mDNS resolves after the receiver was confirmed.
fn update_endpoint_flags(endpoints: &mut HashMap<String, PeerEndpoint>, mac: MacAddr, port: u16, flags: u32) {
    if let Some(endpoint) = endpoints.get_mut(&mac.to_string()).filter(|endpoint| endpoint.port == port) {
        endpoint.flags = Some(flags);
    }
}

/// Sends the selected payload using the receiver's advertised capabilities.
async fn send_file(mac: String, request_id: String, address: MacAddr, addr: SocketAddrV6, radio_peers: watch::Receiver<Vec<PeerInfo>>,
                   flags: u32, payload: Payload, events: broadcast::Sender<Value>, completed: CompletedTransfers, internal: mpsc::Sender<Internal>) {
    eprintln!("PLC110 send started");
    eprintln!("PLC110 send target {mac} -> {addr}");
    let (tx, mut rx) = mpsc::unbounded_channel();
    let progress_events = events.clone();
    let progress_mac = mac.clone();
    let progress_id = request_id.clone();
    let progress = tokio::spawn(async move {
        let mut last_report = None;
        while let Some(event) = rx.recv().await {
            let (state, sent, total) = match event {
                SendEvent::RequestSent => ("asking", 0, 0),
                SendEvent::Accepted => ("sending", 0, 0),
                SendEvent::Progress(p) => {
                    if !report_progress(&mut last_report, Instant::now(), p.sent, p.total) {
                        continue;
                    }
                    ("sending", p.sent, p.total)
                }
            };
            emit(&progress_events, transfer_event(&progress_id, json!({"ev":"transfer","mac":progress_mac,"state":state,"sent":sent,"total":total})));
        }
    });
    let ready = tokio::time::timeout(Duration::from_secs(15), wait_for_peer(radio_peers, address))
        .await.unwrap_or(false);
    let result = if !ready {
        Err(io::Error::new(io::ErrorKind::TimedOut, "AWDL peer did not become valid"))
    } else if !neighbor_present(address) && !ensure_neighbor(address, &mut HashMap::new()) {
        Err(io::Error::other("AWDL neighbor is unavailable"))
    } else { match Identity::load_or_generate(Path::new(STATE)).and_then(|identity| {
        outbound_sender(&identity)
    }) {
        Ok(sender) => {
            // The selected endpoint was already confirmed by discovery.
            eprintln!("PLC110 transfer opening connection to {addr}");
            sender.send(addr, &payload, flags, Some(tx.clone())).await
        }
        Err(error) => Err(error),
    }};
    drop(tx);
    let _ = progress.await;
    let (state, error) = match result {
        Ok(Outcome::Delivered) => ("delivered", String::new()),
        Ok(Outcome::Declined) => ("declined", String::new()),
        Ok(Outcome::Failed(error)) => ("failed", error),
        Err(error) => ("failed", error.to_string()),
    };
    eprintln!("PLC110 send {state}: {error}");
    finish_transfer(&events, &completed, &request_id, json!({"ev":"transfer","mac":mac,"state":state,"error":error}));
    let _ = internal.send(Internal::Finished(mac, request_id)).await;
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    rustls::crypto::ring::default_provider().install_default().expect("crypto provider");
    let listener = listener()?;
    let (commands_tx, mut commands) = mpsc::channel(32);
    let (internal_tx, mut internal) = mpsc::channel(128);
    let (events, _) = broadcast::channel(256);
    let completed = CompletedTransfers::default();
    let mut session: Option<Session> = None;
    let mut pending: HashMap<u64, Request> = HashMap::new();
    let mut receiving: HashSet<u64> = HashSet::new();
    let mut peers: HashMap<String, (Value, Instant)> = HashMap::new();
    let mut services: HashMap<String, (MacAddr, u16, u32)> = HashMap::new();
    let mut inbound: HashMap<MacAddr, Instant> = HashMap::new();
    let mut peer_endpoints: HashMap<String, PeerEndpoint> = HashMap::new();
    let mut attempted: HashMap<(MacAddr, u16), Instant> = HashMap::new();
    let mut refused: HashMap<(MacAddr, u16), Instant> = HashMap::new();
    let mut discovery_in_flight: HashMap<(MacAddr, u16), JoinHandle<()>> = HashMap::new();
    let mut neighbors: HashMap<MacAddr, (Instant, bool)> = HashMap::new();
    let mut sends: HashMap<String, ActiveSend> = HashMap::new();
    let mut discovering = false;
    let mut scan_since: Option<Instant> = None;
    let mut scan_channel: Option<u8> = None;
    let mut scan_share = false;
    let mut scan_remaining = 0u8;
    let mut last_ble_wake: Option<Instant> = None;
    let mut preferred_channel = 6;
    let mut error = String::new();
    let mut retry_after = Instant::now();
    let mut radio_gate = RadioStartGate::default();
    let mut cellular_guard = CellularGuard::default();
    let mut monitor_health = MonitorHealth::default();
    let mut tick = tokio::time::interval(Duration::from_millis(500));
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;

    loop {
        tokio::select! {
            accepted = listener.accept() => if let Ok((stream, _)) = accepted {
                if authorized(&stream) { tokio::spawn(serve_client(stream, commands_tx.clone(), events.clone())); }
            },
            command = commands.recv() => if let Some(command) = command {
                match command["cmd"].as_str().unwrap_or("") {
                    "transfer_status" => if let Some(id) = command["request_id"].as_str() {
                        if let Some(event) = completed.get(id) { emit(&events, event); }
                    },
                    "reconcile" => {
                        emit(&events, status(session.is_some(), &error));
                        // The broadcast is intentionally transient. Replay active receive
                        // prompts so an Android socket reconnect cannot strand an AirDrop Ask.
                        for request in pending.values() {
                            let (files, urls, total) = match &request.ask.offer {
                                Offer::Files(files) => (files.iter().map(|file| file.name.clone()).collect(), Vec::new(),
                                    files.iter().map(|file| file.size.unwrap_or(0)).sum()),
                                Offer::Urls(urls) => (Vec::new(), urls.clone(), 0),
                            };
                            emit(&events, incoming_event(request.id, Some(request.ask.sender_computer_name.as_str()),
                                Some(request.ask.sender_model_name.as_str()), files, urls, total));
                        }
                    },
                    "inbox" => emit(&events, inbox()),
                    "discover" => {
                        let was_discovering = discovering;
                        discovering = command["on"].as_bool().unwrap_or(false);
                        eprintln!("PLC110 discovery {discovering}");
                        let share_scan = discovering && command["scan"].as_bool().unwrap_or(false);
                        if share_scan != scan_share {
                            scan_share = share_scan;
                            scan_remaining = if share_scan { 3 } else { 0 };
                            scan_since = share_scan.then(Instant::now);
                        }
                        if discovering && !was_discovering {
                            attempted.clear();
                            refused.clear();
                        } else if !discovering {
                            services.clear();
                            inbound.clear();
                            for (_, task) in discovery_in_flight.drain() { task.abort(); }
                        }
                        if let Some(s) = session.as_mut() { s.set_browse(discovering).await; }
                        send_peers(&events, &peers, discovering);
                    }
                    "wake" => {
                        let now = Instant::now();
                        if session.is_some() && !scan_share && scan_remaining == 0
                            && ble_wake_due(last_ble_wake, now)
                        {
                            last_ble_wake = Some(now);
                            scan_remaining = 3;
                            scan_since = Some(now);
                            eprintln!("PLC110 BLE wake requested a channel scan");
                        }
                    },
                    "answer" => if let Some(id) = command["id"].as_u64() {
                        if let Some(request) = pending.remove(&id) {
                            eprintln!("PLC110 answer {id} accept={}", command["accept"]);
                            if command["accept"].as_bool().unwrap_or(false) {
                                receiving.insert(id);
                                request.accept();
                                emit(&events, json!({"ev":"receiving","id":id,"received":0,"total":0}));
                            } else { request.decline(); }
                        }
                    },
                    "cancel" => if let Some(mac) = command["mac"].as_str() {
                        let id = command["request_id"].as_str().unwrap_or("");
                        if sends.get(mac).is_some_and(|send| !same_request(&send.request_id, id)) { continue; }
                        if let Some(send) = sends.remove(mac) { send.task.abort(); }
                        finish_transfer(&events, &completed, id, json!({"ev":"transfer","mac":mac,"state":"cancelled"}));
                    },
                    "send" => if let Some(mac) = command["mac"].as_str() {
                        let request_id = command["request_id"].as_str().filter(|id| id.len() <= 64).unwrap_or("").to_owned();
                        let address = match mac.parse::<MacAddr>() {
                            Ok(address) => address,
                            Err(error) => {
                                eprintln!("PLC110 send rejected mac={mac}: invalid MAC address: {error}");
                                finish_transfer(&events, &completed, &request_id, json!({"ev":"transfer","mac":mac,"state":"failed","error":"Invalid target MAC address"}));
                                continue;
                            }
                        };
                        let Some((index, radio_peers)) = session.as_ref().map(|s| (s.native.index, s.peers.clone())) else {
                            eprintln!("PLC110 send rejected mac={mac}: session is not active");
                            finish_transfer(&events, &completed, &request_id, json!({"ev":"transfer","mac":mac,"state":"failed","error":"Transfer session is not active"}));
                            continue;
                        };
                        if let Some(active) = sends.get(mac) {
                            if !request_id.is_empty() && active.request_id == request_id { continue; }
                            eprintln!("PLC110 send busy mac={mac}: transfer already in progress");
                            finish_transfer(&events, &completed, &request_id, json!({"ev":"transfer","mac":mac,"state":"failed","error":"Transfer already in progress"}));
                            continue;
                        }
                        let payload = match valid_payload(&command) {
                            Ok(payload) => payload,
                            Err(reason) => {
                                eprintln!("PLC110 send rejected mac={mac}: invalid payload: {reason}");
                                finish_transfer(&events, &completed, &request_id, json!({"ev":"transfer","mac":mac,"state":"failed","error":format!("Invalid transfer payload: {reason}")}));
                                continue;
                            }
                        };
                        let Some((endpoint, _)) = peer_endpoints.get(mac).copied()
                            .zip(peers.get(mac).map(|(_, seen)| *seen))
                            .filter(|(_, seen)| endpoint_current(*seen, Instant::now())) else {
                            eprintln!("PLC110 send rejected mac={mac}: receiver unavailable (known_peer={} port={:?})",
                                peers.contains_key(mac), peer_endpoints.get(mac));
                            finish_transfer(&events, &completed, &request_id, json!({"ev":"transfer","mac":mac,"state":"failed","error":"Receiver is unavailable"}));
                            continue;
                        };
                        let port = endpoint.port;
                        // All discovery connections share the same radio. Stop them
                        // before opening a transfer, including probes to other peers.
                        let probes: Vec<_> = discovery_in_flight.drain().collect();
                        for (key, probe) in probes {
                            probe.abort();
                            let _ = probe.await;
                            attempted.insert(key, Instant::now());
                        }
                        eprintln!("PLC110 reserved radio for transfer to {mac}");
                        emit(&events, transfer_event(&request_id, json!({"ev":"transfer","mac":mac,"state":"asking"})));
                        let flags = endpoint.flags.unwrap_or(0);
                        let task = tokio::spawn(send_file(mac.to_string(), request_id.clone(), address, SocketAddrV6::new(address.link_local(), port, 0, index),
                            radio_peers, flags, payload, events.clone(), completed.clone(), internal_tx.clone()));
                        sends.insert(mac.to_string(), ActiveSend { request_id, task });
                    },
                    _ => {}
                }
            },
            event = internal.recv() => match event {
                Some(Internal::Receive(ReceiverEvent::Discovered { peer, request })) => {
                    if let Some(mac) = MacAddr::from_link_local(*peer.ip()) {
                        if !mac.is_multicast() {
                            ensure_neighbor(mac, &mut neighbors);
                            if inbound.insert(mac, Instant::now()).is_none() {
                                eprintln!("PLC110 inbound discovery from {mac}, sender={:?}, model={:?}",
                                    request.sender_computer_name, request.sender_model_name);
                            }
                        }
                    }
                }
                Some(Internal::Receive(ReceiverEvent::Request(request))) => {
                    let id = request.id;
                    eprintln!("PLC110 incoming {id}");
                    let (files, urls, total) = match &request.ask.offer {
                        Offer::Files(files) => (files.iter().map(|f| f.name.clone()).collect::<Vec<_>>(), Vec::new(),
                            files.iter().map(|f| f.size.unwrap_or(0)).sum::<u64>()),
                        Offer::Urls(urls) => (Vec::new(), urls.clone(), 0),
                    };
                    emit(&events, incoming_event(id, Some(request.ask.sender_computer_name.as_str()),
                        Some(request.ask.sender_model_name.as_str()), files, urls, total));
                    pending.insert(id, request);
                }
                Some(Internal::Receive(ReceiverEvent::Progress { id, received, total })) => {
                    emit(&events, json!({"ev":"receiving","id":id,"received":received,"total":total}));
                }
                Some(Internal::Receive(ReceiverEvent::Withdrawn { id })) => {
                    pending.remove(&id);
                    receiving.remove(&id);
                    emit(&events, json!({"ev":"withdrawn","id":id}));
                }
                Some(Internal::Receive(ReceiverEvent::Received { id, paths })) => {
                    eprintln!("PLC110 received {id} items={}", paths.len());
                    pending.remove(&id);
                    receiving.remove(&id);
                    emit(&events, json!({"ev":"received","id":id,"paths":paths}));
                    emit(&events, inbox());
                }
                Some(Internal::Receive(ReceiverEvent::Urls { id, urls })) => {
                    pending.remove(&id);
                    receiving.remove(&id);
                    emit(&events, json!({"ev":"urls","id":id,"urls":urls}));
                }
                Some(Internal::Receive(ReceiverEvent::Failed { id, reason })) => {
                    eprintln!("PLC110 receive failed {id}: {reason}");
                    pending.remove(&id);
                    receiving.remove(&id);
                    emit(&events, json!({"ev":"failed","id":id,"reason":reason}));
                }
                Some(Internal::Found(index, mac, port, name, model)) if probe_current(index, session.as_ref().map(|s| s.native.index)) => {
                    if let Ok(address) = mac.parse::<MacAddr>() { ensure_neighbor(address, &mut neighbors); }
                    remember_endpoint(&mut peer_endpoints, &services, &mac, port);
                    peers.insert(mac.clone(), (json!({"mac":mac,"name":name,"model":model}), Instant::now()));
                    send_peers(&events, &peers, discovering);
                }
                Some(Internal::ServiceFound(instance, mac, port, flags)) if discovering => {
                    ensure_neighbor(mac, &mut neighbors);
                    update_endpoint_flags(&mut peer_endpoints, mac, port, flags);
                    if services.insert(instance, (mac, port, flags)) != Some((mac, port, flags)) {
                        eprintln!("PLC110 mDNS {mac}:{port}");
                        attempted.remove(&(mac, port));
                        refused.remove(&(mac, port));
                    }
                }
                Some(Internal::DiscoveryRefused(index, mac, port)) if probe_current(index, session.as_ref().map(|s| s.native.index)) => {
                    // A listener may open later in the same session. Back off before probing again.
                    if !services.values().any(|&(peer, service_port, _)| peer == mac && service_port == port) {
                        refused.insert((mac, port), Instant::now());
                    }
                    if !sends.contains_key(&mac.to_string())
                        && forget_endpoint(&mut peers, &mut peer_endpoints, mac, port)
                    {
                        send_peers(&events, &peers, discovering);
                    }
                }
                Some(Internal::DiscoveryFailed(index, mac, port)) if probe_current(index, session.as_ref().map(|s| s.native.index)) => {
                    if !sends.contains_key(&mac.to_string())
                        && forget_endpoint(&mut peers, &mut peer_endpoints, mac, port)
                    {
                        send_peers(&events, &peers, discovering);
                    }
                }
                Some(Internal::ServiceLost(instance)) => { services.remove(&instance); }
                Some(Internal::Finished(mac, id)) => {
                    if sends.get(&mac).is_some_and(|send| send.request_id == id) { sends.remove(&mac); }
                }
                _ => {}
            },
            _ = tick.tick() => {
                let wanted = Path::new(ENABLED).exists();
                radio_gate.observe_enabled(wanted);
                if wanted && radio_gate.allows_start() && session.is_none() && Instant::now() >= retry_after {
                    let channel = scan_channel.take().unwrap_or_else(|| {
                        preferred_channel = configured_channel();
                        preferred_channel
                    });
                    match Session::start(internal_tx.clone(), channel).await {
                        Ok(mut s) => {
                            s.set_browse(discovering).await;
                            session = Some(s); error.clear();
                            if scan_remaining > 0 { scan_since = Some(Instant::now()); }
                            emit(&events, status(true, ""));
                        }
                        Err(e) => {
                            error = e.to_string();
                            eprintln!("PLC110 session: {error}");
                            radio_gate.block();
                            emit(&events, status(false, &error));
                        }
                    }
                } else if !wanted {
                    if let Some(s) = session.take() {
                        for (mac, send) in sends.drain() {
                            send.task.abort();
                            finish_transfer(&events, &completed, &send.request_id,
                                json!({"ev":"transfer","mac":mac,"state":"cancelled"}));
                        }
                        for (_, task) in discovery_in_flight.drain() { task.abort(); }
                        pending.clear();
                        receiving.clear();
                        inbound.clear();
                        scan_channel = None;
                        peers.clear();
                        peer_endpoints.clear();
                        services.clear();
                        attempted.clear();
                        neighbors.clear();
                        s.stop();
                        error.clear();
                        emit(&events, status(false, ""));
                        send_peers(&events, &peers, false);
                    }
                }
                let mut switch_to = None;
                if !wanted {
                    cellular_guard = CellularGuard::default();
                    monitor_health = MonitorHealth::default();
                }
                if session.is_none() {
                    monitor_health.clear_observation();
                }
                let cellular_failed = session.is_some() && cellular_guard.failed().await;
                let transfer_active = !monitor_recovery_allowed(pending.len(), receiving.len(), sends.len());
                let monitor_failed = session.is_some() && !transfer_active &&
                    monitor_health.observe(monitor_is_up(), Instant::now());
                if let Some(s) = session.as_ref() {
                    let native_failed = s.native.failed().borrow().is_some();
                    if cellular_failed || native_failed || monitor_failed {
                        let reason = if cellular_failed { "Cellular transport unavailable" }
                            else if native_failed { "Radio stopped" }
                            else { "WonderTap interface went down" };
                        let recover_monitor = monitor_failed && !cellular_failed && !native_failed &&
                            monitor_health.allow_recovery(Instant::now());
                        for (_, task) in discovery_in_flight.drain() { task.abort(); }
                        for (mac, send) in sends.drain() {
                            send.task.abort();
                            finish_transfer(&events, &completed, &send.request_id,
                                json!({"ev":"transfer","mac":mac,"state":"failed","error":reason}));
                        }
                        peers.clear();
                        peer_endpoints.clear();
                        services.clear();
                        inbound.clear();
                        pending.clear();
                        receiving.clear();
                        attempted.clear();
                        if let Some(s) = session.take() { s.stop(); }
                        neighbors.clear();
                        if recover_monitor {
                            // Recover discovery without replaying the failed transfer.
                            retry_after = Instant::now() + Duration::from_secs(5);
                            eprintln!("PLC110 monitor down; restarting session after cooldown");
                        } else {
                            radio_gate.block();
                        }
                        error = reason.into();
                        emit(&events, status(false, &error));
                        continue;
                    }
                    inbound.retain(|_, at| at.elapsed() < Duration::from_secs(45));
                    for peer in s.peers.borrow().iter() { ensure_neighbor(peer.mac, &mut neighbors); }
                    for &(mac, _, _) in services.values() { ensure_neighbor(mac, &mut neighbors); }
                    let now = Instant::now();
                    let protected = scan_protected(discovering, peers.len(), inbound.len(),
                        sends.len(), pending.len(), receiving.len());
                    // Finish existing probes before switching. Starting new ones here can
                    // keep an unrelated AWDL peer on this channel indefinitely.
                    let scan_draining = scan_remaining > 0 && !protected
                        && scan_dwell_complete(scan_since, now);
                    if discovering {
                        let mut candidates: HashMap<MacAddr, u16> = s.peers.borrow().iter()
                            .map(|p| (p.mac, p.airdrop_port.unwrap_or(8770))).collect();
                        for &mac in inbound.keys() { candidates.entry(mac).or_insert(8770); }
                        for &(mac, port, _) in services.values() { candidates.insert(mac, port); }
                        attempted.retain(|(mac, port), _| candidates.get(mac) == Some(port));
                        refused.retain(|(mac, port), _| candidates.get(mac) == Some(port));
                        let now = Instant::now();
                        discovery_in_flight.retain(|key, task| {
                            if task.is_finished() {
                                attempted.insert(*key, now);
                                false
                            } else {
                                true
                            }
                        });
                        // Probe the least recently attempted peer first. One probe
                        // at a time leaves airtime for the TCP and TLS responses.
                        let mut candidates: Vec<_> = candidates.into_iter().collect();
                        candidates.sort_by_key(|(mac, port)| attempted.get(&(*mac, *port)).copied());
                        for (address, port) in candidates {
                            if !probe_allowed(discovering, sends.len(), discovery_in_flight.len()) { break; }
                            let key = (address, port);
                            let mac = address.to_string();
                            if !scan_allows_probe(scan_draining, attempted.contains_key(&key))
                                || sends.contains_key(&mac)
                                || !discovery_due(attempted.get(&key).copied(), now, discovery_in_flight.contains_key(&key), refused.get(&key).copied())
                            {
                                continue;
                            }
                            attempted.insert(key, now);
                            let probe_index = s.native.index;
                            let addr = SocketAddrV6::new(address.link_local(), port, 0, probe_index);
                            let tx = internal_tx.clone();
                            let task = tokio::spawn(async move {
                                match Identity::load_or_generate(Path::new(STATE))
                                    .and_then(|identity| outbound_sender(&identity)) {
                                    Ok(sender) => match sender.discover(addr).await {
                                        Ok(Some(found)) => {
                                            eprintln!("PLC110 discovered {mac}:{port}");
                                            let _ = tx.send(Internal::Found(
                                                probe_index,
                                                mac,
                                                port,
                                                found.computer_name,
                                                found.model_name.unwrap_or_default(),
                                            )).await;
                                        }
                                        other => {
                                            eprintln!("PLC110 discovery {mac}:{port}: {other:?}");
                                            match discovery_failure(&other) {
                                                Some(DiscoveryFailure::Refused) => {
                                                    let _ = tx.send(Internal::DiscoveryRefused(probe_index, address, port)).await;
                                                }
                                                Some(DiscoveryFailure::NotAirDrop) => {
                                                    let _ = tx.send(Internal::DiscoveryFailed(probe_index, address, port)).await;
                                                }
                                                // The last successful discovery expires after 45 seconds.
                                                Some(DiscoveryFailure::Transient) | None => {}
                                            }
                                        }
                                    },
                                    Err(error) => eprintln!("PLC110 discovery {mac}:{port}: {error}"),
                                }
                            });
                            discovery_in_flight.insert(key, task);
                        }
                        let before = peers.len();
                        peers.retain(|_, (_, at)| endpoint_current(*at, now));
                        peer_endpoints.retain(|mac, _| peers.contains_key(mac));
                        if peers.len() != before { send_peers(&events, &peers, discovering); }

                    }
                    // Radio presence alone can belong to a device without AirDrop.
                    // Preserve confirmed activity and let existing probes finish.
                    let idle = !protected && s.peers.borrow().is_empty()
                        && services.is_empty() && discovery_in_flight.is_empty();
                    if restart_share_scan(scan_share, !protected && discovery_in_flight.is_empty(), scan_remaining) {
                        scan_remaining = 3;
                        scan_since = Some(now);
                    }
                    if scan_remaining > 0 {
                        if protected {
                            scan_since = Some(now);
                        } else if scan_dwell_complete(scan_since, now) && discovery_in_flight.is_empty() {
                            let next = if scan_remaining == 1 { preferred_channel }
                                else { next_scan_channel(s.channel, preferred_channel) };
                            scan_remaining -= 1;
                            scan_since = (scan_remaining > 0).then_some(now);
                            if next != s.channel { switch_to = Some(next); }
                        }
                    } else if !scan_share && idle && s.channel != preferred_channel {
                        switch_to = Some(preferred_channel);
                    }
                }
                if let Some(channel) = switch_to {
                    if let Some(s) = session.take() {
                        eprintln!("PLC110 discovery idle on channel {}; scanning channel {channel}", s.channel);
                        s.stop();
                    }
                    scan_channel = Some(channel);
                    scan_since = None;
                    // Endpoints and service records belong to the old interface.
                    peers.clear();
                    peer_endpoints.clear();
                    services.clear();
                    inbound.clear();
                    refused.clear();
                    attempted.clear();
                    neighbors.clear();
                    retry_after = Instant::now();
                    send_peers(&events, &peers, false);
                }
            },
            _ = tokio::signal::ctrl_c() => break,
            _ = terminate.recv() => break,
        }
    }
    if let Some(s) = session { s.stop(); }
    Ok(())
}

#[cfg(test)]
mod tests {
    /// Keeps the active request ID and offer fields stable across socket reconciliation.
    #[test]
    fn replays_incoming_prompt_fields() {
        let event = super::incoming_event(42, Some("Mac mini"), Some("Mac"),
            vec!["test.bin".into()], Vec::new(), 8_388_608);
        assert_eq!(event["ev"], "incoming");
        assert_eq!(event["id"], 42);
        assert_eq!(event["from"], "Mac mini");
        assert_eq!(event["files"][0], "test.bin");
        assert_eq!(event["total"], 8_388_608);
    }

    /// Preserve an active AirDrop exchange while the monitor interface recovers.
    #[test]
    fn monitor_recovery_waits_for_idle_radio() {
        assert!(super::monitor_recovery_allowed(0, 0, 0));
        assert!(!super::monitor_recovery_allowed(1, 0, 0));
        assert!(!super::monitor_recovery_allowed(0, 1, 0));
        assert!(!super::monitor_recovery_allowed(0, 0, 1));
    }

    /// An old cancellation cannot stop a newer send to the same peer.
    #[test]
    fn matches_only_the_active_request() {
        assert!(super::same_request("new", "new"));
        assert!(!super::same_request("new", "old"));
        assert!(super::same_request("new", ""));
    }

    /// Retains only the most recent results and keeps requests independent.
    #[test]
    fn caches_terminal_results_by_request() {
        let completed = super::CompletedTransfers::default();
        let event = super::transfer_event("first", serde_json::json!({"state":"delivered"}));
        completed.remember("", &event);
        assert!(completed.get("").is_none());
        completed.remember("first", &event);
        assert_eq!(completed.get("first").unwrap()["request_id"], "first");
        assert!(completed.get("other").is_none());
        for i in 0..64 { completed.remember(&i.to_string(), &event); }
        assert!(completed.get("first").is_none());
        completed.remember("63", &serde_json::json!({"state":"cancelled"}));
        assert_eq!(completed.get("63").unwrap()["state"], "cancelled");
    }

    /// Checks that progress is bounded and the final count is always reported.
    #[test]
    fn reports_progress_at_a_bounded_rate() {
        let now = std::time::Instant::now();
        let mut last = None;
        assert!(super::report_progress(&mut last, now, 1, 10));
        assert!(!super::report_progress(&mut last, now + std::time::Duration::from_millis(499), 2, 10));
        assert!(super::report_progress(&mut last, now + std::time::Duration::from_millis(500), 3, 10));
        assert!(super::report_progress(&mut last, now + std::time::Duration::from_millis(501), 10, 10));
    }

    /// A slow client remains connected after its broadcast receiver falls behind.
    #[tokio::test]
    async fn client_recovers_from_lag_and_reads_commands() {
        use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
        use tokio::net::UnixStream;
        use tokio::sync::{broadcast, mpsc};
        use std::time::Duration;

        let (server, client) = UnixStream::pair().unwrap();
        let (commands, mut received_commands) = mpsc::channel(4);
        let (events, _) = broadcast::channel(2);
        let task = tokio::spawn(super::serve_client(server, commands, events.clone()));
        tokio::task::yield_now().await;
        for _ in 0..8 {
            events.send(serde_json::json!({"ev":"transfer","state":"sending"})).unwrap();
        }
        events.send(serde_json::json!({"ev":"transfer","state":"delivered"})).unwrap();
        let (read, mut write) = client.into_split();
        let mut lines = BufReader::new(read).lines();
        tokio::time::timeout(Duration::from_secs(2), async {
            loop {
                let line = lines.next_line().await.unwrap().unwrap();
                if line.contains("delivered") { break; }
            }
            write.write_all(b"{\"cmd\":\"status\"}\n").await.unwrap();
            assert_eq!(received_commands.recv().await.unwrap()["cmd"], "status");
        }).await.unwrap();
        task.abort();
    }

    /// Gives transfers priority and permits only one discovery connection.
    #[test]
    fn discovery_shares_the_radio_without_overlapping_connections() {
        assert!(super::probe_allowed(true, 0, 0));
        assert!(!super::probe_allowed(false, 0, 0));
        assert!(!super::probe_allowed(true, 1, 0));
        assert!(!super::probe_allowed(true, 0, 1));
    }

    /// Rejects discovery replies from a stopped or replaced interface.
    #[test]
    fn probe_results_require_the_current_interface() {
        assert!(super::probe_current(119, Some(119)));
        assert!(!super::probe_current(119, Some(120)));
        assert!(!super::probe_current(119, None));
    }

    /// Verifies that discovery completes a TLS 1.2 handshake before sending its request.
    #[tokio::test]
    async fn discovery_uses_anonymous_tls12() {
        use std::io::{Read, Write};
        use std::net::{SocketAddr, TcpListener};
        use std::time::Duration;
        use owly_airdrop::driver::tls;
        use owly_airdrop::proto::{messages::DiscoverResponse, plist};

        let _ = rustls::crypto::ring::default_provider().install_default();
        let identity = tls::Identity::generate().unwrap();
        let server_config = tls::server_config(&identity).unwrap();
        let listener = TcpListener::bind("[::1]:0").unwrap();
        let address = match listener.local_addr().unwrap() {
            SocketAddr::V6(address) => address,
            _ => panic!("expected an IPv6 listener"),
        };
        let server = std::thread::spawn(move || {
            let (socket, _) = listener.accept().unwrap();
            socket.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let connection = rustls::ServerConnection::new(server_config).unwrap();
            let mut stream = rustls::StreamOwned::new(connection, socket);
            let mut request = [0u8; 4096];
            let size = stream.read(&mut request).unwrap();
            assert!(request[..size].starts_with(b"POST /Discover "));
            let has_certificate = stream.conn.peer_certificates().is_some();
            let version = stream.conn.protocol_version();
            let body = plist::to_bytes(&DiscoverResponse {
                receiver_computer_name: Some("Test Mac".into()),
                ..Default::default()
            }.to_plist());
            write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n", body.len()).unwrap();
            stream.write_all(&body).unwrap();
            stream.flush().unwrap();
            (has_certificate, version)
        });
        let sender = super::outbound_sender(&identity).unwrap();
        let found = sender.discover(address).await.unwrap().unwrap();
        assert_eq!(found.computer_name, "Test Mac");
        assert_eq!(server.join().unwrap(), (false, Some(rustls::ProtocolVersion::TLSv1_2)));
    }

    /// Verifies a confirmed receiver gets an offer directly over anonymous TLS 1.2.
    #[tokio::test]
    async fn confirmed_offer_uses_anonymous_tls12() {
        use std::io::{Read, Write};
        use std::net::{SocketAddr, TcpListener};
        use std::time::Duration;
        use owly_airdrop::driver::{sender::Payload, tls};
        use owly_airdrop::proto::sender::Outcome;

        let _ = rustls::crypto::ring::default_provider().install_default();
        let identity = tls::Identity::generate().unwrap();
        let server_config = tls::server_config(&identity).unwrap();
        let listener = TcpListener::bind("[::1]:0").unwrap();
        let address = match listener.local_addr().unwrap() {
            SocketAddr::V6(address) => address,
            _ => panic!("expected an IPv6 listener"),
        };
        let server = std::thread::spawn(move || {
            let (socket, _) = listener.accept().unwrap();
            socket.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
            let connection = rustls::ServerConnection::new(server_config).unwrap();
            let mut stream = rustls::StreamOwned::new(connection, socket);
            let mut request = [0u8; 4096];
            let size = stream.read(&mut request).unwrap();
            assert!(request[..size].starts_with(b"POST /Ask "));
            let has_certificate = stream.conn.peer_certificates().is_some();
            let version = stream.conn.protocol_version();
            stream.write_all(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n").unwrap();
            stream.flush().unwrap();
            (has_certificate, version)
        });
        let sender = super::outbound_sender(&identity).unwrap();
        let payload = Payload::Urls(vec!["https://example.com".into()]);
        assert_eq!(sender.send(address, &payload, 0, None).await.unwrap(), Outcome::Declined);
        assert_eq!(server.join().unwrap(), (false, Some(rustls::ProtocolVersion::TLSv1_2)));
    }

    /// Verifies a stale discovery is refreshed with TLS 1.2 before a separate offer.
    #[tokio::test]
    async fn refreshes_stale_discovery_before_a_separate_offer() {
        use std::io::{Read, Write};
        use std::net::{SocketAddr, TcpListener};
        use std::time::{Duration, Instant};
        use owly_airdrop::driver::{sender::Payload, tls};
        use owly_airdrop::proto::{messages::DiscoverResponse, plist, sender::Outcome};

        let _ = rustls::crypto::ring::default_provider().install_default();
        let identity = tls::Identity::generate().unwrap();
        let server_config = tls::server_config(&identity).unwrap();
        let listener = TcpListener::bind("[::1]:0").unwrap();
        let address = match listener.local_addr().unwrap() {
            SocketAddr::V6(address) => address,
            _ => panic!("expected an IPv6 listener"),
        };
        let server = std::thread::spawn(move || {
            for expected in [b"POST /Discover ".as_slice(), b"POST /Ask ".as_slice()] {
                let (socket, _) = listener.accept().unwrap();
                socket.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
                let connection = rustls::ServerConnection::new(server_config.clone()).unwrap();
                let mut stream = rustls::StreamOwned::new(connection, socket);
                let mut request = [0u8; 4096];
                let size = stream.read(&mut request).unwrap();
                assert!(request[..size].starts_with(expected));
                assert_eq!(stream.conn.protocol_version(), Some(rustls::ProtocolVersion::TLSv1_2));
                assert!(stream.conn.peer_certificates().is_none());
                if expected == b"POST /Discover " {
                    let body = plist::to_bytes(&DiscoverResponse {
                        receiver_computer_name: Some("Test Mac".into()),
                        ..Default::default()
                    }.to_plist());
                    write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n", body.len()).unwrap();
                    stream.write_all(&body).unwrap();
                } else {
                    stream.write_all(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n").unwrap();
                }
                stream.flush().unwrap();
            }
        });
        let sender = super::outbound_sender(&identity).unwrap();
        let payload = Payload::Urls(vec!["https://example.com".into()]);
        let seen = Instant::now() - Duration::from_secs(4);
        assert_eq!(sender.send_from_discovery(address, &payload, 0, None, seen).await.unwrap(), Outcome::Declined);
        server.join().unwrap();
    }

    /// Verifies the PLC110 uses scheduled copies on a fixed channel.
    #[test]
    fn plc110_schedules_unicast_copies() {
        let config = super::radio_config("02:00:00:00:00:01".parse().unwrap(), 6);
        assert!(config.no_ack);
        assert_eq!(config.rate, owly_awdl::TxRate::Ht { mcs: 7, sgi: true });
        assert_eq!(config.radio.presence, owly_awdl::Presence::Fixed);
        assert_eq!(config.radio.channel.0, 6);
        assert_eq!(config.rssi_threshold, None);
        assert!(!config.neighbour_echo);
    }

    use super::CellularGuard;
    use super::{ble_wake_due, canonical_outgoing_file, channel_for_wifi_frequency, discovery_due, neighbor_is_permanent, next_scan_channel, wifi_frequency_from_output};

    #[test]
    fn confirmed_endpoints_expire_at_the_discovery_boundary() {
        use std::time::{Duration, Instant};

        let seen = Instant::now();
        assert!(super::endpoint_current(seen, seen));
        assert!(super::endpoint_current(seen, seen + Duration::from_secs(44)));
        assert!(!super::endpoint_current(seen, seen + Duration::from_secs(45)));
    }

    #[test]
    fn distinguishes_transient_discovery_from_explicit_rejection() {
        use super::{discovery_failure, DiscoveryFailure};
        use std::io::{Error, ErrorKind};

        assert_eq!(discovery_failure(&Ok(Some(()))), None);
        assert_eq!(discovery_failure::<()>(&Ok(None)), Some(DiscoveryFailure::NotAirDrop));
        for kind in [ErrorKind::TimedOut, ErrorKind::ConnectionReset, ErrorKind::UnexpectedEof] {
            assert_eq!(discovery_failure::<()>(&Err(Error::from(kind))), Some(DiscoveryFailure::Transient));
        }
        assert_eq!(
            discovery_failure::<()>(&Err(Error::from(ErrorKind::ConnectionRefused))),
            Some(DiscoveryFailure::Refused)
        );
    }

    #[test]
    fn radio_failure_waits_for_an_airdrop_toggle() {
        let mut gate = super::RadioStartGate::default();
        assert!(gate.allows_start());
        gate.block();
        gate.observe_enabled(true);
        assert!(!gate.allows_start());
        gate.observe_enabled(false);
        assert!(gate.allows_start());
    }

    #[test]
    fn distinguishes_radio_configuration_errors() {
        let unsupported = std::io::Error::new(std::io::ErrorKind::Unsupported, "missing provider");
        let transient = std::io::Error::other("temporary failure");
        assert!(super::is_radio_configuration_error(&unsupported));
        assert!(!super::is_radio_configuration_error(&transient));
    }

    #[test]
    fn removes_only_the_failed_receiver_endpoint() {
        use std::collections::HashMap;
        use std::time::Instant;
        use owly_awdl::MacAddr;
        use serde_json::json;
        let mac: MacAddr = "56:8b:9b:cd:00:ef".parse().unwrap();
        let key = mac.to_string();
        let mut peers = HashMap::from([(key.clone(), (json!({"mac": key}), Instant::now()))]);
        let mut endpoints = HashMap::from([(mac.to_string(), super::PeerEndpoint { port: 8770, flags: None })]);
        assert!(!super::forget_endpoint(&mut peers, &mut endpoints, mac, 8771));
        assert!(peers.contains_key(&mac.to_string()));
        assert!(super::forget_endpoint(&mut peers, &mut endpoints, mac, 8770));
        assert!(!super::forget_endpoint(&mut peers, &mut endpoints, mac, 8770));
        assert!(peers.is_empty() && endpoints.is_empty());
    }

    #[test]
    fn derives_a_stable_local_unicast_awdl_address() {
        let address = super::awdl_address(b"abc");
        assert_eq!(address.to_string(), "ba:78:16:bf:8f:01");
        assert_eq!(address, super::awdl_address(b"abc"));
        assert_ne!(address, super::awdl_address(b"def"));
        assert_eq!(address.0[0] & 3, 2);
        assert_eq!(owly_awdl::MacAddr::from_link_local(address.link_local()), Some(address));
    }

    #[test]
    fn advances_the_persisted_service_index() {
        let dir = std::env::temp_dir().join(format!("plc110-service-index-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("service-update-index");
        std::fs::write(&path, "65534").unwrap();
        assert_eq!(super::service_index(&dir).unwrap(), 65535);
        assert_eq!(super::service_index(&dir).unwrap(), 1);
        std::fs::write(&path, "invalid").unwrap();
        assert_eq!(super::service_index(&dir).unwrap(), 1);
        assert_eq!(super::next_service_index(0), 1);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn derives_identity_from_certificate() {
        let fingerprint = super::certificate_fingerprint(b"abc");
        assert_eq!(fingerprint, "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD");
        assert_eq!(super::service_id(&fingerprint), "ba7816bf8f01");
        let identity = super::Identity::generate().unwrap();
        let config = super::sender_config(&identity);
        assert_eq!(config.sender_id, super::service_id(&super::certificate_fingerprint(identity.certificate_der())));
        assert_eq!(config.model_name, "OnePlus Ace 5 Ultra");
    }

    #[test]
    fn preserves_receiver_capabilities_after_browsing_stops() {
        use owly_awdl::MacAddr;
        use std::collections::HashMap;

        let mac: MacAddr = "56:8b:9b:cd:00:ef".parse().unwrap();
        let other: MacAddr = "56:8b:9b:cd:00:ee".parse().unwrap();
        let mut services = HashMap::new();
        let mut endpoints = HashMap::new();
        services.insert("receiver".into(), (mac, 8770, 0x002));
        super::remember_endpoint(&mut endpoints, &services, &mac.to_string(), 8770);
        services.clear();
        super::remember_endpoint(&mut endpoints, &services, &mac.to_string(), 8770);
        assert_eq!(endpoints[&mac.to_string()].flags, Some(0x002));

        super::update_endpoint_flags(&mut endpoints, other, 8770, 0x089);
        super::update_endpoint_flags(&mut endpoints, mac, 8771, 0x089);
        assert_eq!(endpoints[&mac.to_string()].flags, Some(0x002));
        super::remember_endpoint(&mut endpoints, &services, &mac.to_string(), 8771);
        assert_eq!(endpoints[&mac.to_string()].flags, None);
        super::update_endpoint_flags(&mut endpoints, mac, 8771, 0x089);
        assert_eq!(endpoints[&mac.to_string()].flags, Some(0x089));
        services.insert("receiver".into(), (mac, 8771, 0x002));
        super::remember_endpoint(&mut endpoints, &services, &mac.to_string(), 8771);
        assert_eq!(endpoints[&mac.to_string()].flags, Some(0x002));
    }

    #[test]
    fn uses_capabilities_from_the_matching_receiver_endpoint() {
        use owly_awdl::MacAddr;
        use std::collections::HashMap;

        let mac: MacAddr = "56:8b:9b:cd:00:ef".parse().unwrap();
        let other: MacAddr = "56:8b:9b:cd:00:ee".parse().unwrap();
        let mut services = HashMap::new();
        assert_eq!(super::receiver_flags(&services, mac, 8770), None);
        services.insert("receiver".into(), (mac, 8770, 0x002));
        assert_eq!(super::receiver_flags(&services, mac, 8770), Some(0x002));
        assert_eq!(super::receiver_flags(&services, mac, 8771), None);
        assert_eq!(super::receiver_flags(&services, other, 8770), None);
        services.insert("receiver".into(), (mac, 8770, 0x089));
        assert_eq!(super::receiver_flags(&services, mac, 8770), Some(0x089));
    }

    #[test]
    fn repeats_share_scans_only_when_idle() {
        for share in [false, true] {
            for available in [false, true] {
                for remaining in [0, 1, 3] {
                    assert_eq!(super::restart_share_scan(share, available, remaining), share && available && remaining == 0);
                }
            }
        }
    }

    #[test]
    fn limits_background_ble_scans() {
        use std::time::{Duration, Instant};

        let now = Instant::now();
        assert!(ble_wake_due(None, now));
        assert!(!ble_wake_due(Some(now), now + Duration::from_secs(89)));
        assert!(ble_wake_due(Some(now), now + Duration::from_secs(90)));
    }

    #[test]
    fn preserves_confirmed_activity_during_share_discovery() {
        assert!(super::scan_protected(true, 1, 0, 0, 0, 0));
        assert!(!super::scan_protected(false, 1, 0, 0, 0, 0));
        assert!(super::scan_protected(false, 0, 1, 0, 0, 0));
        assert!(super::scan_protected(false, 0, 0, 1, 0, 0));
        assert!(super::scan_protected(false, 0, 0, 0, 1, 0));
        assert!(super::scan_protected(false, 0, 0, 0, 0, 1));
        assert!(!super::scan_protected(true, 0, 0, 0, 0, 0));
    }

    #[test]
    fn allows_new_endpoints_once_while_draining() {
        assert!(super::scan_allows_probe(false, false));
        assert!(super::scan_allows_probe(false, true));
        assert!(super::scan_allows_probe(true, false));
        assert!(!super::scan_allows_probe(true, true));
    }

    #[test]
    fn drains_probes_after_the_listening_period() {
        use std::time::{Duration, Instant};

        let now = Instant::now();
        assert!(!super::scan_dwell_complete(None, now));
        assert!(!super::scan_dwell_complete(Some(now), now + Duration::from_secs(19)));
        assert!(super::scan_dwell_complete(Some(now), now + Duration::from_secs(20)));
    }

    #[test]
    fn listens_equally_on_each_social_channel() {
        assert_eq!(super::SCAN_DWELL, std::time::Duration::from_secs(20));
    }

    #[test]
    fn scans_social_channels_in_preferred_order() {
        assert_eq!(next_scan_channel(44, 44), 6);
        assert_eq!(next_scan_channel(6, 44), 149);
        assert_eq!(next_scan_channel(149, 44), 44);
        assert_eq!(next_scan_channel(149, 149), 44);
        assert_eq!(next_scan_channel(44, 149), 6);
        assert_eq!(next_scan_channel(6, 149), 149);
        assert_eq!(next_scan_channel(6, 6), 149);
        assert_eq!(next_scan_channel(149, 6), 44);
        assert_eq!(next_scan_channel(44, 6), 6);
        assert_eq!(next_scan_channel(0, 6), 6);
    }

    #[test]
    fn canonicalizes_outgoing_alias_and_rejects_paths_outside_it() {
        use std::fs;
        use std::os::unix::fs::symlink;

        let root = std::env::temp_dir().join(format!(
            "plc110-outgoing-path-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let data = root.join("data");
        let outgoing = data.join("cache/outgoing");
        fs::create_dir_all(&outgoing).unwrap();
        let alias = root.join("user");
        symlink(&data, &alias).unwrap();

        let inside = alias.join("cache/outgoing/inside.txt");
        fs::write(&inside, b"test payload").unwrap();
        let resolved = canonical_outgoing_file(&inside, &alias.join("cache/outgoing")).unwrap();
        assert_eq!(resolved, data.join("cache/outgoing/inside.txt"));

        let outside = root.join("outside.txt");
        fs::write(&outside, b"outside payload").unwrap();
        assert!(canonical_outgoing_file(&outside, &alias.join("cache/outgoing")).is_err());

        let escape = alias.join("cache/outgoing/escape.txt");
        symlink(&outside, &escape).unwrap();
        assert!(canonical_outgoing_file(&escape, &alias.join("cache/outgoing")).is_err());

        let missing = alias.join("cache/outgoing/missing.txt");
        assert!(canonical_outgoing_file(&missing, &alias.join("cache/outgoing")).is_err());
        assert!(canonical_outgoing_file(&inside, &root.join("missing-directory")).is_err());

        fs::remove_dir_all(root).unwrap();
    }

    #[tokio::test]
    async fn waits_for_a_valid_radio_peer() {
        use owly_awdl::{MacAddr, PeerInfo};
        use tokio::sync::watch;

        let mac: MacAddr = "56:8b:9b:cd:00:ef".parse().unwrap();
        let (tx, rx) = watch::channel(Vec::new());
        let waiting = tokio::spawn(super::wait_for_peer(rx, mac));
        tx.send(vec![PeerInfo { mac, name: String::new(), devclass: 0, rssi: None, airdrop_port: None }]).unwrap();
        assert!(waiting.await.unwrap());

        let (tx, rx) = watch::channel(Vec::new());
        drop(tx);
        assert!(!super::wait_for_peer(rx, mac).await);
    }

    #[test]
    fn verifies_the_pinned_neighbor_address_and_state() {
        let host = "56:8b:9b:cd:00:ef";
        assert!(neighbor_is_permanent("fe80::548b:9bff:fecd:ef lladdr 56:8b:9b:cd:00:ef PERMANENT", host));
        assert!(!neighbor_is_permanent("fe80::548b:9bff:fecd:ef FAILED", host));
        assert!(!neighbor_is_permanent("fe80::548b:9bff:fecd:ef lladdr 56:8b:9b:cd:00:ee PERMANENT", host));
        assert!(!neighbor_is_permanent("fe80::548b:9bff:fecd:ef lladdr 56:8b:9b:cd:00:ef STALE", host));
    }

    #[test]
    fn cellular_guard_requires_consecutive_failures() {
        let mut guard = CellularGuard::default();
        assert!(!guard.observe(false));
        assert!(!guard.observe(false));
        assert!(!guard.observe(true));
        assert!(!guard.observe(false));
        assert!(!guard.observe(false));
        assert!(guard.observe(false));
        assert!(guard.observe(false));
        assert!(!guard.observe(true));
    }

    #[test]
    fn discovery_probes_do_not_overlap_and_keep_the_cooldown() {
        use std::time::{Duration, Instant};

        let started = Instant::now();
        assert!(discovery_due(None, started, false, None));
        assert!(!discovery_due(None, started, true, None));
        assert!(!discovery_due(None, started + Duration::from_secs(14), false, Some(started)));
        assert!(discovery_due(None, started + Duration::from_secs(15), false, Some(started)));
        assert!(!discovery_due(Some(started), started + Duration::from_secs(9), false, None));
        assert!(discovery_due(Some(started), started + Duration::from_secs(10), false, None));
    }

    #[test]
    fn parses_connected_wifi_frequency() {
        assert_eq!(
            wifi_frequency_from_output("Connected to aa:bb:cc:dd:ee:ff\n\tfreq: 5240\n"),
            Some(5240)
        );
        assert_eq!(wifi_frequency_from_output("Not connected."), None);
        assert_eq!(wifi_frequency_from_output("\tfreq: unknown\n"), None);
    }

    #[test]
    fn selects_channel_for_five_ghz_wifi() {
        assert_eq!(channel_for_wifi_frequency(Some(5000)), 6);
        assert_eq!(channel_for_wifi_frequency(Some(5240)), 6);
        assert_eq!(channel_for_wifi_frequency(Some(5699)), 6);
        assert_eq!(channel_for_wifi_frequency(Some(5700)), 149);
        assert_eq!(channel_for_wifi_frequency(Some(5899)), 149);
    }

    #[test]
    fn selects_channel_149_for_two_ghz_or_unknown_wifi() {
        for frequency in [None, Some(2437), Some(4999), Some(5900)] {
            assert_eq!(channel_for_wifi_frequency(frequency), 149);
        }
    }
}
