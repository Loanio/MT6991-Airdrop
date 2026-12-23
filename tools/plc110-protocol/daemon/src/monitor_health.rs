//! Detects sustained WonderTap outages and limits automatic session recovery.

use std::time::{Duration, Instant};

const DOWN_GRACE: Duration = Duration::from_secs(3);
const RECOVERY_COOLDOWN: Duration = Duration::from_secs(60);

/// Tracks a down interface across polls and limits repeated radio restarts.
#[derive(Default)]
pub struct MonitorHealth {
    down_since: Option<Instant>,
    last_recovery: Option<Instant>,
}

impl MonitorHealth {
    /// Returns true after the interface has remained down for the grace period.
    pub fn observe(&mut self, up: bool, now: Instant) -> bool {
        if up {
            self.clear_observation();
            return false;
        }
        let since = *self.down_since.get_or_insert(now);
        now.duration_since(since) >= DOWN_GRACE
    }

    /// Clears the current observation when no session owns the interface.
    pub fn clear_observation(&mut self) {
        self.down_since = None;
    }

    /// Allows a recovery only once per cooldown window.
    pub fn allow_recovery(&mut self, now: Instant) -> bool {
        if self.last_recovery.is_some_and(|last| now.duration_since(last) < RECOVERY_COOLDOWN) {
            return false;
        }
        self.last_recovery = Some(now);
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A brief outage or a new session must not trigger recovery.
    #[test]
    fn requires_continuous_outage() {
        let now = Instant::now();
        let mut health = MonitorHealth::default();
        assert!(!health.observe(false, now));
        assert!(!health.observe(false, now + Duration::from_secs(2)));
        assert!(!health.observe(true, now + Duration::from_secs(3)));
        assert!(!health.observe(false, now + Duration::from_secs(4)));
        assert!(health.observe(false, now + Duration::from_secs(7)));
        health.clear_observation();
        assert!(!health.observe(false, now + Duration::from_secs(8)));
    }

    /// Repeated outages inside the cooldown cannot start another recovery.
    #[test]
    fn limits_recovery_frequency() {
        let now = Instant::now();
        let mut health = MonitorHealth::default();
        assert!(health.allow_recovery(now));
        assert!(!health.allow_recovery(now + Duration::from_secs(59)));
        assert!(health.allow_recovery(now + Duration::from_secs(60)));
    }
}
