import time
from datetime import datetime, timezone
from pathlib import Path
import random
from typing import List

from pydantic import TypeAdapter, AwareDatetime

from backend.app.models.object_models import BTS, TelecomEvent


def load_towers(file_path: Path | None = None) -> List[BTS]:
    if file_path is None:
        file_path = Path(__file__).resolve().parent / "network_data.json"
    json_data = Path(file_path).read_text(encoding="utf-8")
    return TypeAdapter(List[BTS]).validate_json(json_data)

def generate_event(tower: BTS, timestamp: AwareDatetime) -> TelecomEvent:
    return TelecomEvent(
        tower_id=tower.tower_id,
        region=tower.region,
        latency_ms=round(random.uniform(10.0, 400.0), 2),
        packet_loss=round(random.uniform(0.0, 15.0), 2),
        throughput_mbps=round(random.uniform(10.0, 500.0), 2),
        active_users=random.randint(0, 1000),
        timestamp=timestamp
    )


def run_simulator(towers: List[BTS], interval_seconds: int = 5):
    cycle = 1

    try:
        while True:
            current_time = datetime.now(timezone.utc)
            print(f"\n--- Cycle {cycle} | Generating {len(towers)} events ---")
            for tower in towers:
                event = generate_event(tower, current_time)
                print(event.model_dump_json())

            cycle += 1
            time.sleep(interval_seconds)
    except KeyboardInterrupt:
        print("\nSimulator stopped.")

if __name__ == "__main__":
    BASE_DIR = Path(__file__).resolve().parent
    NETWORK_DATA_PATH = BASE_DIR / "network_data.json"
    towers_list = load_towers(NETWORK_DATA_PATH)
    run_simulator(towers_list, interval_seconds=5)


