//! Cross-check AWDL wire formats using independent OPAirDrop and PLC110 encoders.

use opairdrop_awdl::{action, frame as opa_frame, Mac, NodeInfo, Schedule};
use owly_awdl::{frame as owly_frame, tlv, Action, Channel, Config, Input, MacAddr, Node,
    Ipv6Packet, Presence, RadioConstraints, Time};

const ADDRESS: [u8; 6] = [0x02, 0x11, 0x22, 0x33, 0x44, 0x55];
const PEER: [u8; 6] = [0x02, 0xaa, 0xbb, 0xcc, 0xdd, 0xee];
const NOW: u64 = 1_000_000;

/// Removes the radio metadata that Owly's MAC parser receives separately.
fn mac_frame(frame: &[u8]) -> &[u8] {
    let length = u16::from_le_bytes([frame[2], frame[3]]) as usize;
    &frame[length..]
}

/// Adds the radiotap header expected by the OPAirDrop reader.
fn with_radiotap(frame: &[u8]) -> Vec<u8> {
    let mut wrapped = opa_frame::radiotap(36).to_vec();
    wrapped.extend_from_slice(frame);
    wrapped
}

/// The OPAirDrop presence encoder produces frames the PLC110 parser can use.
#[test]
fn opa_presence_is_readable_by_plc110() {
    let addr = Mac::from_slice(&ADDRESS).unwrap();
    let node = NodeInfo::master_of(addr, "OPA", 149);
    let schedule = Schedule::anchored(NOW, 149);
    for mif in [false, true] {
        let bytes = action::presence(&node, &schedule, NOW, 42, mif, 36);
        let owly_frame::Received::Action { header, subtype, tlvs, .. } =
            owly_frame::parse(mac_frame(&bytes)).unwrap() else { panic!("expected action") };
        assert_eq!(header.src, MacAddr(ADDRESS));
        assert_eq!(subtype, if mif { owly_frame::subtype::MIF } else { owly_frame::subtype::PSF });
        let advert = tlv::Advert::parse(tlvs).expect("PLC110 accepts OPAirDrop TLVs");
        let sync = advert.sync.expect("sync parameters");
        assert_eq!(sync.master, MacAddr(ADDRESS));
        assert_eq!(sync.next_tu, u16::from(schedule.next_slot_tu(NOW)));
        assert_eq!(sync.aw_counter, schedule.aw_counter(NOW));
        assert_eq!(advert.sequence.unwrap().channels(), [149; 16]);
        assert_eq!(advert.election.unwrap().master, MacAddr(ADDRESS));
        assert_eq!(advert.name.as_deref(), if mif { Some("OPA") } else { None });
        assert_eq!(advert.version, Some((0x34, 1)));
    }
}

/// Frames emitted by the actual PLC110 state machine can be read by OPAirDrop.
#[test]
fn plc110_presence_is_readable_by_opa() {
    let cfg = Config::new(MacAddr(ADDRESS), "PLC110", RadioConstraints {
        channel: Channel(149), presence: Presence::Fixed,
    });
    let mut node = Node::new(cfg, Time(0));
    let mut seen = Vec::new();
    for now in [0, 110 * 1024] {
        for action in node.handle(Input::Timer(Time(now))) {
            let Action::Transmit { frame, .. } = action else { continue };
            if !frame.is_action() { continue }
            let subtype = frame.bytes[30];
            let bytes = with_radiotap(&frame.bytes);
            let list = action::tlvs(&bytes).expect("OPAirDrop accepts PLC110 TLVs");
            assert!(list.iter().any(|t| t.kind == tlv::kind::VERSION && t.body == [0x34, 1]));
            assert_eq!(action::clock_of(&bytes).unwrap().1, node.clock().current_aw(Time(now)));
            assert_eq!(action::map_of(&bytes).unwrap(), [149; 16]);
            assert_eq!(action::election_of(&bytes).unwrap().master, Mac::from_slice(&ADDRESS).unwrap());
            assert_eq!(list.iter().any(|t| t.kind == tlv::kind::ARPA), subtype == owly_frame::subtype::MIF);
            seen.push(subtype);
        }
    }
    assert!(seen.contains(&owly_frame::subtype::PSF));
    assert!(seen.contains(&owly_frame::subtype::MIF));
}

/// Both implementations carry an IPv6 packet with the same addresses and payload.
#[test]
fn data_frames_are_readable_in_both_directions() {
    let src = Mac::from_slice(&ADDRESS).unwrap();
    let dst = Mac::from_slice(&PEER).unwrap();
    let mut packet = vec![0u8; 48];
    packet[0] = 0x60;
    packet[4..6].copy_from_slice(&8u16.to_be_bytes());
    packet[6] = 17;
    packet[7] = 255;
    packet[40..].copy_from_slice(b"probe123");

    let opa = opa_frame::data_frame(src, dst, 12, 34, &packet, 36);
    let owly_frame::Received::Data { header, amsdu, body } =
        owly_frame::parse(mac_frame(&opa)).unwrap() else { panic!("expected data") };
    let packets = owly_frame::msdus(&header, amsdu, body).unwrap();
    assert_eq!(packets.len(), 1);
    assert_eq!((packets[0].src, packets[0].dst), (MacAddr(ADDRESS), MacAddr(PEER)));
    assert_eq!(packets[0].ethertype, 0x86dd);
    assert_eq!(packets[0].payload, packet);

    let owly = owly_frame::data_frame(MacAddr(ADDRESS), MacAddr(PEER), 12, 34, &packet);
    let wrapped = with_radiotap(&owly);
    let opa_frame::Inbound::Ipv6 { src: got_src, dst: got_dst, packet: got } =
        opa_frame::parse(&wrapped).unwrap() else { panic!("expected IPv6") };
    assert_eq!((got_src, got_dst), (src, dst));
    assert_eq!(got, packet);
}

/// A peer using the independent encoder becomes reachable through the PLC110 state machine.
#[test]
fn opa_peer_is_discovered_and_exchanges_ipv6_with_plc110() {
    for channel in [6, 44, 149] {
        let local = MacAddr(ADDRESS);
        let remote = MacAddr(PEER);
        let opa = NodeInfo::master_of(Mac::from_slice(&PEER).unwrap(), "OPA", channel);
        let schedule = Schedule::anchored(NOW, channel);
        let cfg = Config::new(local, "PLC110", RadioConstraints {
            channel: Channel(channel), presence: Presence::Fixed,
        });
        let mut node = Node::new(cfg, Time(NOW));

        let psf = action::presence(&opa, &schedule, NOW, 1, false, 36);
        let actions: Vec<_> = node.handle(Input::Frame {
            rx_time: Time(NOW), rssi: Some(-40), bytes: mac_frame(&psf),
        }).collect();
        assert!(!actions.iter().any(|a| matches!(a, Action::PeerUp(_))));
        assert_eq!(node.stats().rx_malformed, 0);

        let mif = action::presence(&opa, &schedule, NOW + 1, 2, true, 36);
        let actions: Vec<_> = node.handle(Input::Frame {
            rx_time: Time(NOW + 1), rssi: Some(-40), bytes: mac_frame(&mif),
        }).collect();
        assert!(actions.iter().any(|a| matches!(a, Action::PeerUp(p)
            if p.mac == remote && p.name == "OPA")));
        assert!(node.peer(remote).unwrap().valid);
        assert_eq!(node.stats().rx_malformed, 0);

        let inbound = Ipv6Packet::echo_request(remote, local, 7, 1, b"from OPA");
        let frame = opa_frame::data_frame(
            Mac::from_slice(&PEER).unwrap(), Mac::from_slice(&ADDRESS).unwrap(),
            3, 4, &inbound.data, 36,
        );
        let actions: Vec<_> = node.handle(Input::Frame {
            rx_time: Time(NOW + 2), rssi: Some(-40), bytes: mac_frame(&frame),
        }).collect();
        assert!(actions.iter().any(|a| matches!(a, Action::Deliver(p) if p == &inbound)));

        let at = (NOW + 2..NOW + 200_000).step_by(1024)
            .find(|&t| node.may_send(remote, Time(t))).expect("shared transmit window");
        let outbound = Ipv6Packet::echo_request(local, remote, 8, 2, b"from PLC110");
        let actions: Vec<_> = node.handle(Input::Outbound {
            now: Time(at), packet: outbound.clone(),
        }).collect();
        let frame = actions.iter().find_map(|a| match a {
            Action::Transmit { frame, .. } if !frame.is_action() => Some(&frame.bytes),
            _ => None,
        }).expect("PLC110 transmits in the shared window");
        let wrapped = with_radiotap(frame);
        let opa_frame::Inbound::Ipv6 { src, dst, packet } =
            opa_frame::parse(&wrapped).unwrap() else { panic!("expected IPv6") };
        assert_eq!(src, Mac::from_slice(&ADDRESS).unwrap());
        assert_eq!(dst, Mac::from_slice(&PEER).unwrap());
        assert_eq!(packet, outbound.data);
    }
}
