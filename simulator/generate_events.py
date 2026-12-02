import time
from datetime import datetime, timezone
from pathlib import Path
import random
from typing import List
import requests
import logging

from pydantic import TypeAdapter, AwareDatetime

from backend.app.models.object_models import BTS, TelecomEvent

API_URL = "http://127.0.0.1:8000/events"
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s:     %(asctime)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)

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

def send_event(session: requests.Session, event: TelecomEvent) -> None:
    # Serialize Pydantic model to a JSON-compatible dictionary (converts datetime to ISO string)
    payload = event.model_dump(mode="json")

    try:
        response = session.post(API_URL, json=payload, timeout=3.0)
        response.raise_for_status()  # Raises HTTPError for 4xx/5xx responses
        logger.info(f"[SUCCESS] {event.tower_id} -> HTTP {response.status_code}")

    except requests.exceptions.ConnectionError:
        logger.warning(f"[CONNECTION ERROR] {event.tower_id} -> FastAPI server unreachable at {API_URL}")
    except requests.exceptions.Timeout:
        logger.warning(f"[TIMEOUT] {event.tower_id} -> Request timed out")
    except requests.exceptions.HTTPError as e:
        logger.warning(f"[HTTP ERROR] {event.tower_id} -> {e.response.status_code}: {e.response.text}")
    except requests.exceptions.RequestException as e:
        logger.warning(f"[REQUEST FAILED] {event.tower_id} -> {e}")



def run_simulator(towers: List[BTS], interval_seconds: int = 5):
    cycle = 1
    with requests.Session() as session:
        try:
            while True:
                current_time = datetime.now(timezone.utc)
                logger.info(f"\n--- Cycle {cycle} | Generating {len(towers)} events ---")
                for tower in towers:
                    event = generate_event(tower, current_time)
                    send_event(session, event)
                    logger.info(event.model_dump_json())

                cycle += 1
                time.sleep(interval_seconds)
        except KeyboardInterrupt:
            logger.info("\nSimulator stopped.")

if __name__ == "__main__":
    BASE_DIR = Path(__file__).resolve().parent
    NETWORK_DATA_PATH = BASE_DIR / "network_data.json"
    towers_list = load_towers(NETWORK_DATA_PATH)
    run_simulator(towers_list, interval_seconds=5)


