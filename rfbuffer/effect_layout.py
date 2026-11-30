"""Fingerprints of the observed applied-effect layout, verified client only."""

SIGNATURES = {
    0x434004: "8b4dd081c184030000e89e6e0000",
    0x43C2A0: "558bec51894dfc0fb6450c83f803740d0fb64d0c83f90274040cffeb1c0fb6550c83ea0288550c0fb645088b4dfc8d5441180fb6450c8a04028be55dc20800",
    0x43C2E0: "558bec51894dfc0fb6450c83f8037f1b0fb64d100fb655088b45fc8d5450180fb6450c0fb614023bca7c0433c0eb4b0fb6450c83e80288450c0fb64d088b55fc8d04ca0fb64d0c0fb655106bd25c0314888bcae8d864fdff85c0740433c0eb1a0fb645088b4dfc8d14c10fb6450c0fb64d106bc95c030c828bc18be55dc20c00",
    0x412810: "558bec51894dfc8b45fc33c9837804ff0f94c18bc18be55dc3",
    0x43AF1D: "8b55d0c6421e08",
}

# APPLIED_SF::AddSFItem: the application stamp is replaced both on refresh
# and on insertion, at [applied + category*8 + 8][profit*4][slot*4].
# For ordinary beneficial effects this is the pointer at applied + 0x0C.
# Compared only for change; never used to predict buff expiry.
OBSERVATION_SIGNATURES = {
    0x43BC8C: "ff15ec15a4000fb64d088b55e48d4cca080fb655ff8b0c918b55e8890491",
    0x43BDFA: "ff15ec15a4000fb64d088b55e48d4cca080fb655ff0fb675088b7de48d7477180fb67dff0fb6343e8b0c918904b1",
}
