"""Run with a local Playwright installation and Edge; app runs under .venv."""

import os
import secrets
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main() -> None:
    with ExitStack() as stack:
        temp = stack.enter_context(tempfile.TemporaryDirectory())
        env = {**os.environ, "ASTRA_DATA_ROOT": temp, "PYTHONPATH": str(ROOT / "backend")}
        secret = secrets.token_hex(18)
        subprocess.run(
            [
                PYTHON,
                "-c",
                "import sys; from astra.settings import Settings; Settings().provision(sys.stdin.read())",
            ],
            input=secret,
            text=True,
            env=env,
            check=True,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"

        def start(*args: str) -> subprocess.Popen[bytes]:
            proc = subprocess.Popen([PYTHON, "-m", *args], env=env)
            stack.callback(proc.wait, 10)
            stack.callback(proc.terminate)
            return proc

        web = start("astra.web", "--port", str(port))
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(
            channel="msedge", headless=True, args=["--disable-background-networking"]
        )
        stack.callback(browser.close)
        page = browser.new_page(viewport={"width": 1366, "height": 850})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(origin + "/astra/")
                else route.abort()
            ),
        )
        for _ in range(80):
            assert web.poll() is None
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        page.goto(origin + "/astra/")

        def click(name: str) -> None:
            if (
                name in ("研究工作台", "记忆与画像", "交割回放", "系统监控", "研究实验", "系统设置")
                and page.viewport_size
                and page.viewport_size["width"] <= 760
            ):
                page.get_by_role("button", name="更多", exact=True).click(timeout=6000)
            page.get_by_role("button", name=name, exact=True).click(timeout=6000)

        page.locator("input[name=password]").fill(secret)
        page.evaluate("window.loginAt=performance.now()")
        click("登录工作台")
        expect(page.get_by_text("实时同步", exact=True)).to_be_visible()
        expect(page.get_by_text("交割回放 · 账户估值")).to_be_visible()
        print(
            "initial bytes and login-to-dashboard ms",
            page.evaluate(
                """() => [performance.getEntriesByType('resource').filter(r=>r.name.includes('/astra/assets/')).reduce((total,r)=>total+r.encodedBodySize,0),performance.now()-window.loginAt]"""
            ),
        )
        click("折叠导航")
        click("展开导航")
        click("系统设置")
        click("进入维护")
        click("确认进入维护")
        expect(page.get_by_text("Ⅱ 已锁定", exact=False)).to_be_visible()
        page.reload()
        click("退出维护")
        page.locator("dialog[open] input[name=reason]").fill("离线复核")
        page.locator("dialog[open] input[name=password]").fill(secret)
        click("确认退出维护")
        expect(page.get_by_text("Ⅱ 已锁定", exact=False)).to_have_count(0)
        click("系统监控")
        expect(page.get_by_text("Web 进程与心跳")).to_be_visible()
        expect(page.get_by_text("同盘剩余")).to_be_visible()
        click("研究工作台")
        page.locator("#question").fill("虚构样本的经营现金流有何反证？")
        click("提交研究")
        expect(page.get_by_text("排队中").first).to_be_visible()
        assert "/research/" in page.url
        click("模型设置")
        page.locator("select[name=model]").select_option("offline-research-compact")
        page.locator("input[name=cny_per_million]").fill("3.2")
        page.locator("input[name=reason]").fill("模拟切换")
        page.locator("input[name=password]").fill(secret)
        with page.expect_response(
            lambda res: res.url.endswith("/models") and res.request.method == "POST"
        ) as pending:
            click("保存设置")
        assert pending.value.json()["data"]["version"] == 2
        # Produce a lost lease via the queue API, advancing only the fixture clock.
        subprocess.run(
            [
                PYTHON,
                "-c",
                """
from astra import scheduler as q
from astra.database import connect
from astra.settings import Settings
from datetime import timedelta
with connect(Settings().path) as db:
    assert q.claim(db,'abandoned')
    later=q._now()+timedelta(seconds=40)
    q._now=lambda:later
    assert q.claim(db,'replacement') is None
""",
            ],
            env=env,
            check=True,
        )
        page.reload()
        click("复核并重新入队")
        page.locator("input[name=reason]").fill("确认无真实副作用")
        page.locator("input[name=password]").fill(secret)
        with page.expect_response(lambda res: res.url.endswith("/review")) as reviewed:
            click("确认重新入队")
        assert reviewed.value.status == 202
        start("astra.worker")
        expect(page.get_by_text("模拟报告")).to_be_visible(timeout=10000)
        expect(page.get_by_text("SIM-A-v2")).to_be_visible()
        expect(page.locator("article")).to_contain_text("offline-research-v1")
        page.locator("#question").fill("切换后复验")
        click("提交研究")
        expect(page.locator("article")).to_contain_text("offline-research-compact", timeout=10000)
        for width in (1366, 360):
            page.set_viewport_size({"width": width, "height": 820})
            overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            print("viewport", width, "overflow", overflow)
            assert overflow == 0
        click("记忆与画像")
        page.wait_for_url("**/astra/memory")
        page.reload()
        expect(page.get_by_text("研究记忆 · 2")).to_be_visible()
        expect(page.get_by_text("后续意图 · 2")).to_be_visible()
        click("盘点资源")
        expect(page.get_by_text("同盘剩余")).to_be_visible()
        page.locator("select[name=level]").select_option("3")
        expect(page.get_by_text("历史披露（已修订）")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        click("3 月样本")
        expect(page.get_by_text("研究记忆 · 0")).to_be_visible()
        expect(page.locator(".profile")).to_contain_text("SIM-A-v1")
        expect(page.locator(".profile")).not_to_contain_text("SIM-A-v2")
        click("当前")
        page.get_by_role("link", name="查看研究").first.click()
        expect(page.get_by_text("模拟报告")).to_be_visible()
        print("PASS: memory, data intentions, quota, historical profile, report link")
        click("市场时点")
        page.wait_for_url("**/astra/market")
        page.reload()
        expect(page.get_by_text("80 CNY", exact=True)).to_be_visible()
        expect(page.get_by_text("事件时间线 · 2")).to_be_visible()
        expect(page.get_by_text("独立模拟持仓提醒 · 1")).to_be_visible()
        page.get_by_text("来源明细 · 2").click()
        expect(page.get_by_text("SIM-PRESS · PRESS-A")).to_be_visible()
        assert page.locator('a[href*="fixture.invalid"]').count() == 0
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        click("空白时点")
        expect(page.get_by_role("button", name="委托现金流研究")).to_be_disabled()
        expect(page.get_by_text("该时点暂无事件记录。")).to_be_visible()
        click("3 月样本")
        expect(page.get_by_text("100 CNY", exact=True)).to_be_visible()
        expect(page.get_by_text("事件时间线 · 1")).to_be_visible()
        expect(page.get_by_text("模拟甲修订现金流")).to_have_count(0)
        click("委托现金流研究")
        expect(page.get_by_text("SIM-A-v1", exact=True)).to_be_visible(timeout=10000)
        expect(page.get_by_text("SIM-A-v2", exact=True)).to_have_count(0)
        print("PASS: 360px market deep link, April revision, empty state, March research")
        click("研究实验")
        page.wait_for_url("**/astra/development")
        click("启动自主探索")
        expect(page.get_by_text("等待同链事件", exact=True)).to_be_visible(timeout=18000)
        click("记忆与画像")
        page.locator(".calibration input[name=p]").fill("0.2")
        page.locator(".calibration input[name=reason]").fill("模拟复核")
        click("追加修订")
        expect(page.get_by_text("修订 v2 · 20%", exact=False)).to_be_visible()
        click("研究实验")
        click("推进模拟时钟")
        expect(page.get_by_text("假设被否定", exact=True)).to_be_visible(timeout=18000)
        expect(page.get_by_text("不行动 · NO_ACTION")).to_have_count(2)
        click("记忆与画像")
        expect(page.get_by_text("已验证 · y=0", exact=False)).to_be_visible()
        expect(page.locator(".scorecard").first).to_contain_text("0.36")
        expect(page.locator(".scorecard").last).to_contain_text("0.04")
        expect(page.locator(".calibration input[name=p]")).to_have_count(0)
        page.get_by_text("概率分箱", exact=True).first.click()
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        click("3 月样本")
        expect(page.locator(".calibration")).to_have_count(0)
        print("PASS: frozen first score, revision, independent result, historical exclusion")
        click("研究实验")
        expect(page.get_by_text("假设被否定", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        page.locator("input[name=reason]").fill("仅登记模拟开发建议")
        click("接受建议")
        expect(page.get_by_text("已接受", exact=True)).to_be_visible(timeout=8000)
        with page.expect_download() as export:
            click("导出 Markdown")
        assert "补充连续期间现金流对比工具" in export.value.path().read_text(encoding="utf-8")
        print("PASS: exploration, revision wake, rejection, Markdown export")
        page.get_by_role("link", name="研究报告").first.click()
        expect(page.get_by_text("模拟报告")).to_be_visible()
        click("紧急停止")
        click("确认紧急停止")
        expect(page.get_by_text("Ⅱ 已锁定", exact=False)).to_be_visible()
        page.reload()
        expect(page.get_by_text("模拟报告")).to_be_visible()
        expect(page.get_by_role("button", name="解除紧急停止")).to_be_visible()
        click("交割回放")
        page.wait_for_url("**/astra/portfolio")
        page.reload()
        expect(page.get_by_text("尚无期初记录", exact=False)).to_be_visible()

        def statement(kind: str, button: str, fields: dict[str, str], version: int) -> None:
            if kind != "REVERSE":
                page.locator(".ledger select[name=kind]").select_option(kind)
            for name, value in {"time": "10:00:00", **fields, "password": secret}.items():
                page.locator(f".ledger input[name={name}]").fill(value)
            if kind in ("BUY", "SELL"):
                page.locator(".ledger select[name=fee_status]").select_option("CONFIRMED")
            with page.expect_response(lambda r: r.url.endswith("/portfolio/records")) as response:
                click(button)
            assert response.value.status == 200
            expect(
                page.locator(".ledger").get_by_text(f"版本 {version}", exact=True)
            ).to_be_visible()

        statement(
            "OPEN",
            "确认记录期初",
            {
                "reference": "SIM-OPEN",
                "cash": "20000",
                "frozen": "0",
                "quantity": "0",
                "sellable": "0",
                "cost": "0",
            },
            1,
        )
        statement(
            "BUY",
            "确认记录买入",
            {
                "execution_id": "SIM-001",
                "order_id": "SIM-O1",
                "price": "18.72",
                "quantity": "100",
                "fee": "5",
            },
            2,
        )
        expect(page.locator(".ledger-metrics")).to_contain_text("18123.00")
        click("查看第二交易日")
        expect(page.locator(".ledger-metrics")).to_contain_text("可卖（股）100")
        click("返回最新记录")
        statement(
            "RECONCILE",
            "确认对账",
            {
                "reference": "SIM-OK",
                "cash": "18123",
                "frozen": "0",
                "quantity": "100",
                "sellable": "0",
                "fees": "5",
                "reason": "核对隔离样本",
            },
            3,
        )
        expect(page.get_by_text("核对一致", exact=False)).to_be_visible()
        click("冲正此笔")
        statement("REVERSE", "确认记录冲正", {"reason": "样本更正"}, 4)
        expect(page.locator(".ledger-metrics")).to_contain_text("20000.00")
        expect(page.get_by_text("新增风险已锁定", exact=False)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        print("PASS: locked SIM entry, T+1 preview, reconciliation and reversal")
        statement(
            "RECONCILE",
            "确认对账",
            {
                "reference": "SIM-SECOND",
                "cash": "20000",
                "frozen": "0",
                "quantity": "0",
                "sellable": "0",
                "fees": "0",
                "reason": "冲正核对",
            },
            5,
        )
        click("解除紧急停止")
        page.locator("dialog[open] input[name=reason]").fill("继续隔离测试")
        page.locator("dialog[open] input[name=password]").fill(secret)
        click("确认解除紧急停止")
        expect(page.get_by_role("button", name="紧急停止", exact=True)).to_be_visible()
        click("风控演练")
        page.wait_for_url("**/astra/trades")

        def risk(label: str, order: str = "") -> None:
            click(label)
            page.locator(".risk-lab input[name=reason]").fill("仅模拟")
            page.locator(".risk-lab input[name=password]").fill(secret)
            if order:
                page.locator(".risk-lab input[name=order_id]").fill(order)
            with page.expect_response(
                lambda r: r.url.endswith("/risk-lab") and r.request.method == "POST"
            ) as response:
                click("确认记录")
            assert response.value.status == 200
            expect(page.locator(".risk-lab form")).to_have_count(0)

        risk("注入回撤 8%")
        risk("注入净值回升")
        page.reload()
        expect(page.get_by_text("持久回撤锁：收紧", exact=False)).to_be_visible()
        risk("人工复位回撤锁")
        risk("创建固定试件")
        risk("确认已读")
        risk("记录已人工提交", "SIM-PART")
        click("交割回放")
        statement(
            "BUY",
            "确认记录买入",
            {
                "execution_id": "SIM-P1",
                "order_id": "SIM-PART",
                "quantity": "37",
                "price": "12",
                "fee": "5",
            },
            6,
        )
        click("风控演练")
        expect(page.get_by_text("人工状态：部分成交", exact=False)).to_be_visible()
        risk("推进至到期")
        risk("记录余单已取消")
        expect(page.get_by_text("已成交 37 / 100 股", exact=False)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        print("PASS: persistent drawdown lock, manual reset, partial fills after expiration")
        click("ASTRA 对话")
        page.locator("textarea[name=message]").fill("离线样本的现金流")
        click("发送研究消息")
        expect(page.locator(".cmd-chat .answer")).to_contain_text("离线模拟回复", timeout=18000)
        page.reload()
        expect(page.locator(".cmd-chat .answer")).to_have_count(1)
        click("模拟断线")
        expect(page.get_by_role("button", name="模拟重连")).to_be_visible()
        page.locator("textarea[name=feishu_text]").fill("/research 虚构样本的现金流")
        click("发送模拟事件")
        expect(page.locator(".cmd-chat .answer")).to_have_count(2, timeout=16000)
        click("刷新投递")
        expect(
            page.locator(".feishu article[data-kind=receipt][data-status=queued]")
        ).to_have_count(1)
        click("模拟重连")
        result = page.locator(".feishu article[data-kind=result][data-status=sent]")
        for _ in range(8):
            click("刷新投递")
            if result.count():
                break
            page.wait_for_timeout(400)
        expect(result).to_have_count(1)
        result.get_by_role("button", name="确认收到卡片").click()
        acknowledged = page.locator(".feishu article[data-kind=result][data-status=acknowledged]")
        expect(acknowledged).to_have_count(1)
        acknowledged.get_by_role("link", name="打开关联页面").click()
        expect(page.get_by_text("模拟报告")).to_be_visible()
        print("PASS: SIM private message, reconnect, callback and research link")
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        click("系统监控")
        expect(page.get_by_text("Web 进程与心跳")).to_be_visible()
        click("系统设置")
        expect(page.get_by_text("独立控制", exact=True)).to_be_visible()
        click("总览")
        expect(page.get_by_text("交割回放 · 账户估值")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
        print("PASS: ten routes, mobile navigation, chat and offline controls")
        assert not errors, errors
        print(
            "PASS: Edge login, queued research, live report, evidence, deep link, persistent lock"
        )


if __name__ == "__main__":
    main()
