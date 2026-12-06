"""H18 daily logger for Kalshi KXFEDDECISION books and CME FedWatch.

Read-only. The Kalshi client it uses has no order methods. CME credentials,
when present, are read from the environment and are never written into a snapshot.
"""

SCHEMA_VERSION = 1
SERIES = "KXFEDDECISION"
