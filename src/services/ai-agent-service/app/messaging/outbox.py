"""Agent outbox relay (B4): kabul edilen işin accepted olayını broker'a taşır.

Desen: [ENG-OUTBOX#C1] iş verisiyle aynı transaction'da saklanan mesajı ayrı
relay broker'a yayınlar — DB commit'i ile broker yayını arasındaki çift yazma
problemi ele alınır. Kayıt yayınlanamadıysa beklemede kalır; relay tekrar
yayınlayabilir ([ENG-OUTBOX#C2]) — karşı taraftaki projection idempotentliği
B5'in sorumluluğudur.

Kurallar:
- Yayın confirm bekleyerek yapılır ([RMQ-CONFIRMS#C1]: confirm broker kabulü,
  işin bitmesi değildir); confirm geldiğinde kayıt published işaretlenir.
- Confirm kaybı/bağlantı hatasında kayıt beklemede kalır (``published_at``
  yazılmaz), hata ``last_error`` alanında görünür olur; lease bitiminde yeniden
  denenir.
- ``claim_outbox_batch`` run başına ilk yayınlanmamış olayı ayırır. Bir olay
  onaylanmadan aynı run'ın sonraki olayı yayınlanmaz.

NOT: Relay türden bağımsızdır — B4 accepted olayını, B5 progress/mode_selected/
needs_input/terminal olaylarını AYNI tablo ve relay üzerinden taşır; tür
politikası publisher'ın ``publish_envelope`` yön/üretici denetimindedir.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from .contracts import AgentEnvelope
from .job_store import JobStore
from .publisher import BrokerPublisher

__all__ = ["OutboxRelay", "RelayBatchResult"]


def _decode_envelope(raw: Any) -> AgentEnvelope:
    """asyncpg jsonb kolonlarını str döndürür; hem dict hem str kabul edilir."""

    if isinstance(raw, (str, bytes, bytearray)):
        data = json.loads(raw)
    else:
        data = raw
    return AgentEnvelope.model_validate(data)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RelayBatchResult:
    """Tek ``run_once`` çevriminin sonucu."""

    claimed: int
    published: int
    failed: int


class OutboxRelay:
    """Bekleyen outbox kayıtlarını confirm'lu yayınlar; ömür: ``run_once``/``run_forever``."""

    def __init__(
        self,
        store: JobStore,
        publisher: BrokerPublisher,
        *,
        batch_size: int = 32,
        lease_seconds: float = 30.0,
    ) -> None:
        self._store = store
        self._publisher = publisher
        self._batch_size = batch_size
        self._lease_seconds = lease_seconds

    async def run_once(self) -> RelayBatchResult:
        """Bir batch bekleyen kaydı yayınlar; çağıran döngüyü kurar."""

        claimed = 0
        published = 0
        failed = 0
        while claimed < self._batch_size:
            rows = await self._store.claim_outbox_batch(
                limit=self._batch_size - claimed, lease_seconds=self._lease_seconds
            )
            if not rows:
                break
            claimed += len(rows)
            for row in rows:
                if await self._publish_row(row):
                    published += 1
                else:
                    failed += 1
            if failed:
                # A failed head is eligible for retry on the next cycle.
                break
        return RelayBatchResult(claimed=claimed, published=published, failed=failed)

    async def _publish_row(self, row: Any) -> bool:
        outbox_id = row["outbox_id"]
        publish_attempts = row["publish_attempts"]
        try:
            envelope = _decode_envelope(row["envelope"])
            result = await self._publisher.publish_envelope(envelope)
        except Exception as exc:  # yapılandırma/çözümleme hatası: beklemede bırak
            logger.exception("outbox kaydı yayınlanamadı: outbox_id=%s", outbox_id)
            await self._store.record_outbox_failure(outbox_id, repr(exc), publish_attempts=publish_attempts)
            return False
        if result.confirmed:
            if not await self._store.mark_outbox_published(outbox_id, publish_attempts=publish_attempts):
                logger.debug("outbox onayı eski sahiplikte geldi: outbox_id=%s", outbox_id)
                return False
            logger.info(
                "outbox olayı yayınlandı: outbox_id=%s message_id=%s type=%s",
                outbox_id,
                row["message_id"],
                row["message_type"],
            )
            return True
        # returned (unroutable) veya beklenmeyen onay: confirm yok → beklemede kalır.
        await self._store.record_outbox_failure(outbox_id, result.detail or "confirm alınamadı",
                                                publish_attempts=publish_attempts)
        logger.warning(
            "outbox kaydı confirm almadı: outbox_id=%s detail=%s",
            outbox_id,
            result.detail,
        )
        return False
