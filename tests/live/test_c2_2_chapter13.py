"""C2-10: the Chapter 13 end-to-end scenario (XWF-01) with live models through the gateway. The unchanged scenario test
(tests/test_xwf01_scenario.py) is run as is: its assertions are the Chapter 13 outcomes, so any difference between the
live extraction and the fixture surfaces as a precise failure. Test DB + mail simulator; nothing is sent externally."""
from __future__ import annotations

import pytest

from tests.live.conftest import Ledger
from tests.test_xwf01_scenario import test_chapter13_end_to_end as _scenario


@pytest.mark.c2(id="C2-10", reserve_usd=0.40)
def test_c2_10_chapter13_end_to_end_live(login):
    if Ledger.sonnet_missing:
        pytest.skip("claude-sonnet-5-5 deployment missing")
    _scenario(login)
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models.platform import Execution, MailMessage

    with SessionLocal() as db:  # nothing left the simulator
        sent = db.execute(select(MailMessage).where(MailMessage.direction == "out")).scalars().all()
        assert sent and all(m.provider_message_id.startswith("<sim-") for m in sent)
        assert all(e.target_mode == "simulator" for e in db.execute(select(Execution)).scalars())
        print(f"\n[C2-10] outbound messages={len(sent)} (all simulator), executions all simulator")
