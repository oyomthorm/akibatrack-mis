"""Founding Customer Program -- 22-slide product-first sales deck.

Part 1 (slides 1-13): Jamii Sacco MIS product capability.
Part 2 (slides 14-22): the founding customer offer.

Every visual is a native PowerPoint shape -- no external images,
no matplotlib, fully editable in PowerPoint. Regenerate with:

    python ops/scripts/build_founding_deck.py
"""

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

_NAVY = RGBColor(0x14, 0x28, 0x50)
_NAVY_LT = RGBColor(0x1F, 0x3A, 0x63)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_OFF_WHITE = RGBColor(0xF8, 0xF8, 0xF5)
_TEXT = RGBColor(0x33, 0x33, 0x33)
_MUTED = RGBColor(0x77, 0x77, 0x77)
_GOLD = RGBColor(0xC8, 0xA8, 0x50)
_GREEN = RGBColor(0x2E, 0x8B, 0x57)
_RED = RGBColor(0xB0, 0x30, 0x30)
_BLUE_LT = RGBColor(0xEE, 0xF5, 0xFF)
_BLUE_BD = RGBColor(0xB8, 0xCC, 0xE4)
_GREEN_LT = RGBColor(0xF0, 0xF5, 0xEE)
_GREEN_BD = RGBColor(0xB8, 0xCC, 0xB0)
_GRAY = RGBColor(0xE8, 0xE8, 0xE8)
_GRAY_BD = RGBColor(0x99, 0x99, 0x99)
_CREAM = RGBColor(0xFF, 0xF8, 0xE1)

_W = Inches(13.333)
_H = Inches(7.5)


def _new(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def _bg(slide, color):
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, _W, _H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = color
    bg.line.fill.background()
    return bg


def _box(
    slide, x, y, w, h, text, size=18, color=_TEXT, bold=False, align=PP_ALIGN.LEFT, italic=False
):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(size)
    p.font.bold = bold
    p.font.italic = italic
    p.font.color.rgb = color
    p.font.name = "Calibri"
    p.alignment = align
    return tb


def _card(slide, x, y, w, h, fill=_WHITE, line=None, radius=0.05):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    if line is not None:
        shp.line.color.rgb = line
        shp.line.width = Pt(1.25)
    else:
        shp.line.fill.background()
    shp.adjustments[0] = radius
    shp.shadow.inherit = False
    return shp


def _bullets(slide, x, y, w, h, items, size=14, color=_TEXT, gap=6):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = "- " + item
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.font.name = "Calibri"
        p.space_after = Pt(gap)
    return tb


def _pill(slide, x, y, w, h, text, fill=_NAVY, fg=_WHITE, size=12, bold=True):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    shp.line.fill.background()
    shp.adjustments[0] = 0.5
    shp.shadow.inherit = False
    tf = shp.text_frame
    tf.margin_left = Inches(0.06)
    tf.margin_right = Inches(0.06)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(size)
    p.font.bold = bold
    p.font.color.rgb = fg
    p.font.name = "Calibri"
    p.alignment = PP_ALIGN.CENTER
    return shp


def slide_01_title(prs):
    """Hero title: Jamii Sacco MIS wordmark, product framing, founding program subtitle."""
    s = _new(prs)
    _bg(s, _NAVY)
    accent = s.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.6), Inches(1.2), Inches(0.05)
    )
    accent.fill.solid()
    accent.fill.fore_color.rgb = _GOLD
    accent.line.fill.background()
    _box(
        s,
        Inches(0.8),
        Inches(1.8),
        Inches(11.7),
        Inches(0.5),
        "Jamii Sacco MIS",
        size=22,
        color=_GOLD,
        bold=True,
    )
    _box(
        s,
        Inches(0.8),
        Inches(2.5),
        Inches(11.7),
        Inches(1.5),
        "One system for the whole SACCO",
        size=54,
        color=_WHITE,
        bold=True,
    )
    _box(
        s,
        Inches(0.8),
        Inches(4.1),
        Inches(11.7),
        Inches(1.0),
        "Members, savings, shares, loans, cash, bank, ledger, returns, DSR,\
 and anomaly detection -- built for Uganda, aligned with UMRA.",
        size=20,
        color=_WHITE,
    )
    _box(
        s,
        Inches(0.8),
        Inches(6.4),
        Inches(11.7),
        Inches(0.5),
        "FOUNDING CUSTOMER PROGRAM  |  10 SACCOs  |  Half price for year one",
        size=16,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_02_glance(prs):
    """3x4 module grid: what the system ships with on day one."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Jamii Sacco MIS at a Glance",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Twelve modules. One tenant. Fully integrated -- no bolt-ons, no third-party licenses.",
        size=14,
        color=_MUTED,
    )

    tiles = [
        (
            "Members",
            "KYC, NIN, beneficiaries, next-of-kin, statement cards.",
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "Savings",
            "Products, accounts, deposits, withdrawals, interest.",
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        ("Shares", "Products, purchases, dividends, share-out runs.", _BLUE_LT, _BLUE_BD, _NAVY),
        (
            "Loans",
            "Origination, approval, schedule, guarantors, collateral, arrears.",
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "Cash & Bank",
            "Cash sessions, movements, bank accounts, statement import, reconciliation.",
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "General Ledger",
            "Chart of accounts, journal entries, trial balance, period close.",
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "Regulatory Returns",
            "12 return types, approval workflow, period lifecycle.",
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "Data Protection (DSR)",
            "Export, erasure, 10-year escrow, audit-preserved.",
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "Anomaly Detection",
            "5 rule families, alerts, digest, dashboard.",
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "Governance",
            "Body + position catalogue, appointments, SOD.",
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "Audit & Security",
            "Hash-chained log, RLS, maker-checker, TOTP 2FA.",
            _CREAM,
            _GOLD,
            _NAVY,
        ),
        (
            "Multi-branch",
            "Per-branch ledgers, tenant-isolated, consolidated reporting.",
            _CREAM,
            _GOLD,
            _NAVY,
        ),
    ]
    x0, y0 = Inches(0.6), Inches(1.4)
    tw, th = Inches(3.95), Inches(1.8)
    gap = Inches(0.12)
    for i, (title, body, fill, border, textcolor) in enumerate(tiles):
        col = i % 3
        row = i // 3
        cx = x0 + col * (tw + gap)
        cy = y0 + row * (th + gap)
        _card(s, cx, cy, tw, th, fill=fill, line=border, radius=0.06)
        _box(
            s,
            cx + Inches(0.2),
            cy + Inches(0.15),
            tw - Inches(0.4),
            Inches(0.35),
            title,
            size=15,
            color=textcolor,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.2),
            cy + Inches(0.6),
            tw - Inches(0.4),
            Inches(1.1),
            body,
            size=11,
            color=_TEXT,
        )


def slide_03_core(prs):
    """Five core-operations panels: members / savings / shares / loans / cash-bank."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Core Operations",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "The five workflows your staff touch every day.",
        size=14,
        color=_MUTED,
    )

    panels = [
        (
            "Members",
            [
                "Full KYC lifecycle",
                "NIN validation + hash",
                "Beneficiaries",
                "Next-of-kin",
                "Status workflow",
            ],
        ),
        (
            "Savings",
            [
                "Products + rates",
                "Deposit / withdrawal",
                "Backdated adjustments",
                "Statement cards",
                "Interest accrual",
            ],
        ),
        (
            "Shares",
            [
                "Product catalogue",
                "Purchase tracking",
                "Dividend allocations",
                "Share-out runs",
                "Certificates",
            ],
        ),
        (
            "Loans",
            [
                "Origination",
                "Approval workflow",
                "Disbursement",
                "Repayment + arrears",
                "Collateral + guarantors",
            ],
        ),
        (
            "Cash & Bank",
            [
                "Cash sessions",
                "Denomination counts",
                "Close-with-variance",
                "Statement import",
                "Auto-match reconciliation",
            ],
        ),
    ]
    x0, y0 = Inches(0.5), Inches(1.5)
    pw, ph = Inches(2.4), Inches(5.2)
    gap = Inches(0.1)
    for i, (title, items) in enumerate(panels):
        cx = x0 + i * (pw + gap)
        _card(s, cx, y0, pw, ph, fill=_WHITE, line=_GRAY_BD, radius=0.04)
        header = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, y0, pw, Inches(0.7))
        header.fill.solid()
        header.fill.fore_color.rgb = _NAVY
        header.line.fill.background()
        header.adjustments[0] = 0.15
        _box(
            s,
            cx,
            y0 + Inches(0.18),
            pw,
            Inches(0.4),
            title,
            size=16,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _bullets(
            s,
            cx + Inches(0.15),
            y0 + Inches(0.9),
            pw - Inches(0.3),
            ph - Inches(1.05),
            items,
            size=12,
        )

    footer = s.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.5), Inches(6.85), Inches(12.3), Inches(0.4)
    )
    footer.fill.solid()
    footer.fill.fore_color.rgb = _CREAM
    footer.line.color.rgb = _GOLD
    footer.line.width = Pt(1.5)
    footer.adjustments[0] = 0.3
    _box(
        s,
        Inches(0.5),
        Inches(6.88),
        Inches(12.3),
        Inches(0.35),
        "All five share one general ledger, one audit chain, one tenancy boundary.",
        size=13,
        color=_NAVY,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_04_money_flow(prs):
    """Money in, money out: 5-stage pipeline from transaction to report."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Money In, Money Out",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Every shilling posts to a double-entry ledger. No shortcuts, no shadow balances.",
        size=14,
        color=_MUTED,
    )

    stages = [
        ("Transaction", ["Deposit", "Withdrawal", "Loan disbursement", "Bank import"]),
        ("Postings", ["Debit + credit", "Tenant-scoped", "Timestamped", "Audited"]),
        ("GL", ["Chart of accounts", "Per-tenant", "Period-aware", "Adjustable"]),
        ("Trial Balance", ["Debits = credits", "Per-period", "Real-time", "Reconcilable"]),
        ("Reports", ["Statements", "UMRA returns", "Audit trail", "Exports"]),
    ]
    x0, y0 = Inches(0.45), Inches(2.0)
    bw, bh = Inches(2.25), Inches(4.0)
    gap = Inches(0.28)
    arrow_w = Inches(0.18)
    for i, (title, items) in enumerate(stages):
        cx = x0 + i * (bw + gap + arrow_w)
        _card(s, cx, y0, bw, bh, fill=_WHITE, line=_GRAY_BD, radius=0.04)
        head = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, y0, bw, Inches(0.6))
        head.fill.solid()
        head.fill.fore_color.rgb = _NAVY
        head.line.fill.background()
        head.adjustments[0] = 0.15
        _box(
            s,
            cx,
            y0 + Inches(0.13),
            bw,
            Inches(0.4),
            title,
            size=13,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _bullets(
            s,
            cx + Inches(0.1),
            y0 + Inches(0.75),
            bw - Inches(0.2),
            bh - Inches(0.85),
            items,
            size=10,
            gap=5,
        )
        if i < 4:
            ax = cx + bw + Inches(0.03)
            arrow = s.shapes.add_shape(
                MSO_SHAPE.RIGHT_ARROW, ax, y0 + Inches(1.85), arrow_w, Inches(0.3)
            )
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = _GOLD
            arrow.line.fill.background()

    footer = s.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(6.2), Inches(12.4), Inches(0.8)
    )
    footer.fill.solid()
    footer.fill.fore_color.rgb = _CREAM
    footer.line.color.rgb = _GOLD
    footer.line.width = Pt(1.5)
    footer.adjustments[0] = 0.15
    _box(
        s,
        Inches(0.65),
        Inches(6.3),
        Inches(12.0),
        Inches(0.6),
        "Financial statements and regulatory returns read from the same trial balance. Close a period, both update together.",
        size=13,
        color=_NAVY,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_05_multibranch(prs):
    """Multi-branch: HQ + 3 branches with consolidated ledger + RLS callout."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Multi-Branch, By Design",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Each branch has its own staff, cash, and ledger. HQ sees everything -- consolidated.",
        size=14,
        color=_MUTED,
    )

    hq_x, hq_y = Inches(0.6), Inches(1.6)
    hq_w, hq_h = Inches(9.3), Inches(0.9)
    _card(s, hq_x, hq_y, hq_w, hq_h, fill=_NAVY, line=_GOLD, radius=0.15)
    _box(
        s,
        hq_x,
        hq_y + Inches(0.15),
        hq_w,
        Inches(0.45),
        "HQ / Main Branch",
        size=20,
        color=_WHITE,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        hq_x,
        hq_y + Inches(0.6),
        hq_w,
        Inches(0.25),
        "Consolidated ledger + returns + audit chain",
        size=11,
        color=_GOLD,
        align=PP_ALIGN.CENTER,
    )

    callout_x, callout_y = Inches(10.2), Inches(1.6)
    _card(
        s,
        callout_x,
        callout_y,
        Inches(2.5),
        Inches(2.4),
        fill=_GREEN_LT,
        line=_GREEN_BD,
        radius=0.06,
    )
    _box(
        s,
        callout_x + Inches(0.15),
        callout_y + Inches(0.15),
        Inches(2.2),
        Inches(0.3),
        "Tenant isolation",
        size=13,
        color=_GREEN,
        bold=True,
    )
    _box(
        s,
        callout_x + Inches(0.15),
        callout_y + Inches(0.55),
        Inches(2.2),
        Inches(1.7),
        "Row-level security on 76 tables. A branch on tenant A cannot read tenant B rows, even under SQL injection.",
        size=10,
        color=_TEXT,
    )

    branches = [
        (Inches(0.6), "Branch A"),
        (Inches(3.4), "Branch B"),
        (Inches(6.2), "Branch C"),
    ]
    branch_w, branch_h = Inches(2.6), Inches(1.6)
    by = Inches(4.2)
    for bx, name in branches:
        _card(s, bx, by, branch_w, branch_h, fill=_BLUE_LT, line=_BLUE_BD, radius=0.06)
        _box(
            s,
            bx + Inches(0.2),
            by + Inches(0.2),
            branch_w - Inches(0.4),
            Inches(0.4),
            name,
            size=15,
            color=_NAVY,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            bx + Inches(0.2),
            by + Inches(0.7),
            branch_w - Inches(0.4),
            Inches(0.7),
            "Cash session, tellers, members",
            size=10,
            color=_TEXT,
            align=PP_ALIGN.CENTER,
        )
        line_x = bx + branch_w / 2 - Inches(0.03)
        line_y = hq_y + hq_h
        line_h = by - line_y
        conn = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, line_x, line_y, Inches(0.06), line_h)
        conn.fill.solid()
        conn.fill.fore_color.rgb = _GOLD
        conn.line.fill.background()

    _box(
        s,
        Inches(0.6),
        Inches(6.4),
        Inches(12.1),
        Inches(0.5),
        "Add a branch in minutes. Reports consolidate automatically. Growth is not a re-platforming exercise.",
        size=14,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_06_returns(prs):
    """UMRA regulatory returns -- 8 SACCO return types."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Regulatory Returns, Built In",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "UMRA-aligned per S.I. 51/2020 Schedule 4. Filed through built-in approval workflow.",
        size=14,
        color=_MUTED,
    )

    sacco_returns = [
        ("Balance Sheet", "Assets + liabilities", _BLUE_LT, _BLUE_BD, _NAVY),
        ("Income Statement", "Revenue + expense", _BLUE_LT, _BLUE_BD, _NAVY),
        ("Savings Statement", "Deposits + withdrawals", _BLUE_LT, _BLUE_BD, _NAVY),
        ("Investment", "Portfolio + returns", _BLUE_LT, _BLUE_BD, _NAVY),
        ("Capital Adequacy", "Capital ratio", _GREEN_LT, _GREEN_BD, _GREEN),
        ("Risk Classification", "NPL portfolio", _GREEN_LT, _GREEN_BD, _GREEN),
        ("Liquidity", "Cash + reserves", _GREEN_LT, _GREEN_BD, _GREEN),
        ("Other Disclosures", "Supplementary", _CREAM, _GOLD, _NAVY),
    ]
    x0, y0 = Inches(0.55), Inches(1.4)
    tw, th = Inches(2.85), Inches(1.55)
    gap_x = Inches(0.2)
    gap_y = Inches(0.15)
    for i, (name, desc, fill, border, textcolor) in enumerate(sacco_returns):
        col = i % 4
        row = i // 4
        cx = x0 + col * (tw + gap_x)
        cy = y0 + row * (th + gap_y)
        _card(s, cx, cy, tw, th, fill=fill, line=border, radius=0.06)
        tab = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, cx, cy, Inches(0.15), th)
        tab.fill.solid()
        tab.fill.fore_color.rgb = textcolor
        tab.line.fill.background()
        _box(
            s,
            cx + Inches(0.25),
            cy + Inches(0.2),
            tw - Inches(0.35),
            Inches(0.5),
            name,
            size=14,
            color=textcolor,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.25),
            cy + Inches(0.85),
            tw - Inches(0.35),
            Inches(0.5),
            desc,
            size=11,
            color=_TEXT,
        )

    footer_y = y0 + 2 * (th + gap_y) + Inches(0.4)
    _box(
        s,
        Inches(0.55),
        footer_y,
        Inches(12.2),
        Inches(0.5),
        "Approval workflow  |  Period lifecycle  |  Reopen with reason  |  Immutable audit trail",
        size=13,
        color=_NAVY,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_07_dsr(prs):
    """Data Subject Rights (DPA 2019): export / erase / audit pillars + escrow."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Data Protection, Built to the Letter",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Uganda Data Protection and Privacy Act, 2019. Three member rights, three operations.",
        size=14,
        color=_MUTED,
    )

    pillars = [
        (
            "EXPORT",
            "Member can obtain their data",
            [
                "Staff-mediated JSON",
                "12 data sections",
                "Once per request, one audit row",
                "Signed URLs, 5-min TTL",
            ],
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "ERASE",
            "Member can have identity removed",
            [
                "Pseudonymize, not delete",
                "Financial records untouched",
                "Next-of-kin hard-delete",
                "Documents wiped from S3",
            ],
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "AUDIT",
            "Every operation is recorded",
            [
                "Hash-chained log preserved",
                "Escrow reads permission-gated",
                "T13 daily verifier",
                "10-year retention per Reg 33",
            ],
            _CREAM,
            _GOLD,
            _NAVY,
        ),
    ]
    x0, y0 = Inches(0.55), Inches(1.4)
    pw, ph = Inches(4.0), Inches(3.6)
    gap = Inches(0.2)
    for i, (name, tagline, items, fill, border, textcolor) in enumerate(pillars):
        cx = x0 + i * (pw + gap)
        _card(s, cx, y0, pw, ph, fill=fill, line=border, radius=0.06)
        _pill(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.2),
            Inches(1.5),
            Inches(0.4),
            name,
            fill=textcolor,
            fg=_WHITE,
            size=12,
        )
        _box(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.75),
            pw - Inches(0.4),
            Inches(0.5),
            tagline,
            size=13,
            color=textcolor,
            bold=True,
        )
        _bullets(
            s,
            cx + Inches(0.2),
            y0 + Inches(1.35),
            pw - Inches(0.4),
            ph - Inches(1.5),
            items,
            size=11,
            gap=8,
        )

    escrow_y = y0 + ph + Inches(0.2)
    _card(
        s,
        Inches(0.55),
        escrow_y,
        Inches(12.2),
        Inches(1.55),
        fill=RGBColor(0xF0, 0xF5, 0xEE),
        line=_GREEN_BD,
        radius=0.06,
    )
    _box(
        s,
        Inches(0.75),
        escrow_y + Inches(0.13),
        Inches(4.0),
        Inches(0.35),
        "The escrow that makes it work",
        size=14,
        color=_GREEN,
        bold=True,
    )
    _box(
        s,
        Inches(0.75),
        escrow_y + Inches(0.55),
        Inches(11.8),
        Inches(0.95),
        "Erased PII is sealed in member_pii_escrow -- encrypted, tenant-scoped, retained 10 years per S.I. 51/2020 Reg 33(1). Every read requires a written business reason and generates an audit row. Compliance officers can answer an UMRA inspection while day-to-day staff cannot identify the member from the working records.",
        size=12,
        color=_TEXT,
    )

    _box(
        s,
        Inches(0.55),
        Inches(7.0),
        Inches(12.2),
        Inches(0.35),
        "Worked example: member exits, 90 days later PII auto-erases. Financial records remain.",
        size=12,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_08_anomaly(prs):
    """Anomaly detection: 5 rule families, alerts, digest, dashboard."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Anomaly Detection, Watching Quietly",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Five rule families. Real alerts, not noise. Board-level digest weekly.",
        size=14,
        color=_MUTED,
    )

    families = [
        (
            "DATA",
            "Data integrity",
            ["Member without NIN", "Duplicate national ID", "Orphan beneficiary"],
        ),
        (
            "ACCESS",
            "Access patterns",
            ["Off-hours login", "New country login", "Repeated authz fail"],
        ),
        ("EGRESS", "Data leaving", ["Bulk export", "Unusual download", "First-time API call"]),
        (
            "TRANSACTION",
            "Money movement",
            ["Structuring below threshold", "Large cash", "Backdated post > 30d"],
        ),
        ("SYSTEM", "System health", ["RLS denied", "Chain verify fail", "Outbox stall"]),
    ]
    x0, y0 = Inches(0.45), Inches(1.4)
    cw, ch = Inches(2.4), Inches(4.0)
    gap = Inches(0.1)
    for i, (name, tagline, items) in enumerate(families):
        cx = x0 + i * (cw + gap)
        _card(s, cx, y0, cw, ch, fill=_WHITE, line=_GRAY_BD, radius=0.04)
        head = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, y0, cw, Inches(0.9))
        head.fill.solid()
        head.fill.fore_color.rgb = _NAVY
        head.line.fill.background()
        head.adjustments[0] = 0.12
        _box(
            s,
            cx,
            y0 + Inches(0.1),
            cw,
            Inches(0.35),
            name,
            size=15,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            cx,
            y0 + Inches(0.5),
            cw,
            Inches(0.3),
            tagline,
            size=10,
            color=_GOLD,
            align=PP_ALIGN.CENTER,
        )
        _bullets(
            s,
            cx + Inches(0.12),
            y0 + Inches(1.1),
            cw - Inches(0.24),
            Inches(2.7),
            items,
            size=10,
            gap=6,
        )

    _pill(
        s,
        Inches(0.45),
        y0 + ch + Inches(0.15),
        Inches(1.8),
        Inches(0.35),
        "Alerts",
        fill=_RED,
        fg=_WHITE,
        size=11,
    )
    _pill(
        s,
        Inches(2.35),
        y0 + ch + Inches(0.15),
        Inches(1.8),
        Inches(0.35),
        "Digest",
        fill=_GREEN,
        fg=_WHITE,
        size=11,
    )
    _pill(
        s,
        Inches(4.25),
        y0 + ch + Inches(0.15),
        Inches(1.8),
        Inches(0.35),
        "Dashboard",
        fill=_GOLD,
        fg=_WHITE,
        size=11,
    )
    _box(
        s,
        Inches(6.15),
        y0 + ch + Inches(0.15),
        Inches(6.3),
        Inches(0.4),
        "Alerts fire on breach. Weekly digest to board. Dashboard tracks open items.",
        size=11,
        color=_TEXT,
    )

    _box(
        s,
        Inches(0.45),
        Inches(6.85),
        Inches(12.4),
        Inches(0.4),
        "SAR-tag + export shipped as stub -- expanded Phase 10+ as AML reporting matures.",
        size=11,
        color=_MUTED,
        align=PP_ALIGN.CENTER,
    )


def slide_09_security(prs):
    """Five-layer security stack: defence in depth."""
    purple_lt = RGBColor(0xEE, 0xE8, 0xF5)
    purple_bd = RGBColor(0xB0, 0xA8, 0xC8)
    purple_fg = RGBColor(0x50, 0x30, 0x80)
    red_lt = RGBColor(0xF5, 0xE8, 0xE8)
    red_bd = RGBColor(0xC8, 0xA8, 0xB0)
    red_fg = RGBColor(0x80, 0x30, 0x40)
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Defence in Depth",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Five independent controls. Each assumes the one below will fail.",
        size=14,
        color=_MUTED,
    )

    layers = [
        (
            "IDENTITY",
            "TOTP 2FA | Argon2id | Session + recovery | Lockout",
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "TENANCY",
            "RLS-strict on 76 tables | Per-request context | No cross-tenant SQL",
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "AUDIT",
            "Hash-chained log (T13 verifier) | Every write captured | Tamper-evident",
            _CREAM,
            _GOLD,
            _NAVY,
        ),
        (
            "CRYPTO",
            "pgcrypto at rest | NIN encrypted + hash | Escrow blob encrypted",
            purple_lt,
            purple_bd,
            purple_fg,
        ),
        (
            "CONTROLS",
            "Maker-checker | RBAC | Materiality thresholds | SOD rules",
            red_lt,
            red_bd,
            red_fg,
        ),
    ]
    x0, y0 = Inches(0.55), Inches(1.4)
    lw, lh = Inches(11.2), Inches(0.9)
    gap = Inches(0.12)
    for i, (name, body, fill, border, textcolor) in enumerate(layers):
        cy = y0 + i * (lh + gap)
        _card(s, x0, cy, lw, lh, fill=fill, line=border, radius=0.06)
        tab = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x0, cy, Inches(2.0), lh)
        tab.fill.solid()
        tab.fill.fore_color.rgb = textcolor
        tab.line.fill.background()
        tab.adjustments[0] = 0.1
        _box(
            s,
            x0,
            cy + Inches(0.22),
            Inches(2.0),
            Inches(0.45),
            name,
            size=13,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            x0 + Inches(2.2),
            cy + Inches(0.22),
            lw - Inches(2.4),
            Inches(0.5),
            body,
            size=12,
            color=_TEXT,
        )

    strip_h = 5 * lh + 4 * gap
    strip_x = x0 + lw + Inches(0.15)
    _card(s, strip_x, y0, Inches(1.4), strip_h, fill=_NAVY, line=_GOLD, radius=0.08)
    _box(
        s,
        strip_x,
        y0 + Inches(1.8),
        Inches(1.4),
        Inches(0.4),
        "ROTATE",
        size=12,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        strip_x,
        y0 + Inches(2.2),
        Inches(1.4),
        Inches(0.4),
        "IF ONE",
        size=12,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        strip_x,
        y0 + Inches(2.6),
        Inches(1.4),
        Inches(0.4),
        "FAILS",
        size=12,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )

    _box(
        s,
        Inches(0.55),
        Inches(7.0),
        Inches(12.2),
        Inches(0.35),
        "Threat model: T10 Celery cross-tenant, T13 audit tamper, T23 DSR-as-evidence-erasure. All mitigated.",
        size=11,
        color=_MUTED,
        align=PP_ALIGN.CENTER,
    )


def slide_10_gov(prs):
    """Governance + SOD: maker-checker chain, thresholds, graduation."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Governance and SOD",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Segregation of duties. Threshold rules. Approval chains a manual system cannot replicate.",
        size=14,
        color=_MUTED,
    )

    steps = [
        ("Maker", "Initiates the transaction", "Teller, loan officer, or portal"),
        ("Threshold", "Below limit: auto-post", "Above: escalate to approver"),
        ("Checker", "Different user approves", "Self-approval refused"),
        ("Post", "Writes to ledger + audit", "Immutable, tamper-evident"),
    ]
    x0, y0 = Inches(0.55), Inches(1.5)
    sw, sh = Inches(2.7), Inches(1.9)
    gap = Inches(0.42)
    for i, (name, sub, detail) in enumerate(steps):
        cx = x0 + i * (sw + gap)
        fill = _BLUE_LT if i % 2 == 0 else _GREEN_LT
        border = _BLUE_BD if i % 2 == 0 else _GREEN_BD
        _card(s, cx, y0, sw, sh, fill=fill, line=border, radius=0.06)
        _pill(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.15),
            sw - Inches(0.4),
            Inches(0.35),
            name,
            fill=_NAVY,
            fg=_WHITE,
            size=12,
        )
        _box(
            s,
            cx + Inches(0.15),
            y0 + Inches(0.65),
            sw - Inches(0.3),
            Inches(0.5),
            sub,
            size=11,
            color=_NAVY,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.15),
            y0 + Inches(1.2),
            sw - Inches(0.3),
            Inches(0.6),
            detail,
            size=10,
            color=_TEXT,
        )
        if i < 3:
            ax = cx + sw + Inches(0.06)
            arrow = s.shapes.add_shape(
                MSO_SHAPE.RIGHT_ARROW, ax, y0 + Inches(0.85), Inches(0.3), Inches(0.25)
            )
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = _GOLD
            arrow.line.fill.background()

    bottom_y = y0 + sh + Inches(0.4)
    panels = [
        (
            "Thresholds",
            ["Per tenant per module", "Cash > X needs approver", "Loan > Y needs approver"],
        ),
        ("Graduation", ["Teller starts small", "Track record accumulates", "Limits auto-escalate"]),
        (
            "Governance",
            ["Body + position catalogue", "Appointments tracked", "Board membership enforced"],
        ),
    ]
    px = Inches(0.55)
    pw = Inches(4.0)
    pgap = Inches(0.15)
    ph = Inches(2.0)
    for i, (title, items) in enumerate(panels):
        cx = px + i * (pw + pgap)
        _card(s, cx, bottom_y, pw, ph, fill=_WHITE, line=_GRAY_BD, radius=0.04)
        _box(
            s,
            cx + Inches(0.2),
            bottom_y + Inches(0.15),
            pw - Inches(0.4),
            Inches(0.4),
            title,
            size=14,
            color=_NAVY,
            bold=True,
        )
        _bullets(
            s,
            cx + Inches(0.2),
            bottom_y + Inches(0.65),
            pw - Inches(0.4),
            ph - Inches(0.75),
            items,
            size=10,
            gap=5,
        )


def slide_11_focus(prs):
    """SACCO-only positioning. No editions, no gates, just SACCO."""
    s = _new(prs)
    _bg(s, _NAVY)
    _box(
        s,
        Inches(0.6),
        Inches(0.5),
        Inches(12.1),
        Inches(0.4),
        "JAMII SACCO MIS",
        size=18,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        Inches(0.6),
        Inches(1.0),
        Inches(12.1),
        Inches(1.0),
        "Built for SACCOs. Only SACCOs.",
        size=48,
        color=_WHITE,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        Inches(0.6),
        Inches(2.5),
        Inches(12.1),
        Inches(0.9),
        "Every module. Every control. Every report. Nothing diluted for another operating model.",
        size=20,
        color=_WHITE,
        align=PP_ALIGN.CENTER,
    )
    pillars = [
        (
            "No edition gates",
            "Every feature is on for you. No configuration to unlock what a SACCO needs.",
        ),
        (
            "No compromises",
            "One roadmap driven by SACCO workflows, not split across multiple editions.",
        ),
        (
            "No re-platforming",
            "You grow within the platform. New branches, new members, new products -- all native.",
        ),
    ]
    x0, y0 = Inches(0.6), Inches(3.9)
    cw, ch = Inches(3.95), Inches(2.3)
    gap = Inches(0.2)
    for i, (title, body) in enumerate(pillars):
        cx = x0 + i * (cw + gap)
        _card(s, cx, y0, cw, ch, fill=_WHITE, line=_GOLD, radius=0.06)
        _box(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.2),
            cw - Inches(0.4),
            Inches(0.5),
            title,
            size=17,
            color=_NAVY,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.8),
            cw - Inches(0.4),
            Inches(1.3),
            body,
            size=13,
            color=_TEXT,
        )
    _box(
        s,
        Inches(0.6),
        Inches(6.6),
        Inches(12.1),
        Inches(0.5),
        "Jamii Sacco MIS  |  One platform. One focus. Your SACCO.",
        size=14,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_12_growth(prs):
    """Four-tier growth ladder with caps and upgrade triggers."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "A Path to Grow Into",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Start where you are. Upgrade when you grow. No re-platforming.",
        size=14,
        color=_MUTED,
    )

    tiers = [
        ("Starter", "250k", "100 members", "1 branch", "5 GB", "Email support"),
        ("Growth", "600k", "500 members", "5 branches", "20 GB", "Priority support"),
        ("Professional", "1.2M", "2,000 members", "10 branches", "50 GB", "SLA + credits"),
        ("Enterprise", "Custom", "Unlimited", "Unlimited", "Unlimited", "Dedicated infra"),
    ]
    x0, y0 = Inches(0.55), Inches(1.7)
    base_w, base_h = Inches(3.0), Inches(3.6)
    gap = Inches(0.1)
    step_h = Inches(0.55)
    for i, (name, price, mem, br, storage, support) in enumerate(tiers):
        cx = x0 + i * (base_w + gap)
        step_up = i * step_h
        tier_y = y0 + (Inches(1.65) - step_up)
        th = base_h + step_up
        fill = _BLUE_LT if i < 2 else (_CREAM if i == 2 else RGBColor(0xF0, 0xE0, 0xE0))
        border = _BLUE_BD if i < 2 else (_GOLD if i == 2 else _RED)
        _card(s, cx, tier_y, base_w, th, fill=fill, line=border, radius=0.06)
        head = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, tier_y, base_w, Inches(0.75))
        head.fill.solid()
        head.fill.fore_color.rgb = _NAVY if i < 3 else _GOLD
        head.line.fill.background()
        head.adjustments[0] = 0.12
        _box(
            s,
            cx,
            tier_y + Inches(0.15),
            base_w,
            Inches(0.4),
            name,
            size=16,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            cx,
            tier_y + Inches(0.55),
            base_w,
            Inches(0.25),
            price + (" UGX/mo" if price != "Custom" else ""),
            size=11,
            color=_WHITE,
            align=PP_ALIGN.CENTER,
        )
        specs = ["Members: " + mem, "Branches: " + br, "Storage: " + storage, "Support: " + support]
        _bullets(
            s,
            cx + Inches(0.15),
            tier_y + Inches(0.95),
            base_w - Inches(0.3),
            th - Inches(1.1),
            specs,
            size=10,
            gap=6,
        )

    _box(
        s,
        Inches(0.55),
        Inches(6.55),
        Inches(12.2),
        Inches(0.5),
        "Outgrow a tier? We migrate you up in a day. Your data, your audit chain, your members -- all preserved.",
        size=13,
        color=_NAVY,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_13_impl(prs):
    """Three implementation tiers + support SLA row + migration callout."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Implementation and Support",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Three paths to go live. Migration is included regardless of tier.",
        size=14,
        color=_MUTED,
    )

    paths = [
        (
            "Self-Service",
            "Free",
            [
                "Guided setup wizard",
                "CSV import tooling",
                "Async help via email",
                "Go live in 2-4 weeks",
            ],
        ),
        (
            "Guided",
            "500,000 UGX",
            [
                "Everything in Self-Service",
                "Weekly check-in with our team",
                "Chart-of-accounts review",
                "Go live in 1-2 weeks",
            ],
        ),
        (
            "White-Glove",
            "1,500,000 UGX",
            [
                "Everything in Guided",
                "On-site data migration",
                "Staff training on-site",
                "Go live in 1 week",
            ],
        ),
    ]
    x0, y0 = Inches(0.55), Inches(1.4)
    cw, ch = Inches(4.05), Inches(3.5)
    gap = Inches(0.15)
    for i, (name, price, items) in enumerate(paths):
        cx = x0 + i * (cw + gap)
        fill = _OFF_WHITE if i == 0 else (_BLUE_LT if i == 1 else _CREAM)
        border = _GRAY_BD if i == 0 else (_BLUE_BD if i == 1 else _GOLD)
        _card(s, cx, y0, cw, ch, fill=fill, line=border, radius=0.06)
        _box(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.15),
            cw - Inches(0.4),
            Inches(0.4),
            name,
            size=16,
            color=_NAVY,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.55),
            cw - Inches(0.4),
            Inches(0.35),
            price,
            size=13,
            color=_GOLD,
            bold=True,
        )
        _bullets(
            s,
            cx + Inches(0.2),
            y0 + Inches(1.05),
            cw - Inches(0.4),
            ch - Inches(1.2),
            items,
            size=11,
            gap=6,
        )

    mig_y = y0 + ch + Inches(0.2)
    _card(
        s,
        Inches(0.55),
        mig_y,
        Inches(12.2),
        Inches(1.0),
        fill=RGBColor(0xF5, 0xEE, 0xEE),
        line=_RED,
        radius=0.06,
    )
    _box(
        s,
        Inches(0.75),
        mig_y + Inches(0.13),
        Inches(4.0),
        Inches(0.35),
        "Migration is always included",
        size=14,
        color=_RED,
        bold=True,
    )
    _box(
        s,
        Inches(0.75),
        mig_y + Inches(0.5),
        Inches(11.8),
        Inches(0.45),
        "Members, savings balances, loans, share history, and collateral imported from your current system at no extra cost. Rate card prices only the setup services above.",
        size=11,
        color=_TEXT,
    )

    sla_y = mig_y + Inches(1.2)
    _box(
        s,
        Inches(0.55),
        sla_y,
        Inches(12.2),
        Inches(0.35),
        "Support SLA by tier",
        size=13,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.55),
        sla_y + Inches(0.4),
        Inches(12.2),
        Inches(0.4),
        "Starter + Growth: 99% uptime, same-day email.   Professional: 99.5% uptime, service credits.   Enterprise: 99.9% uptime, contractual credits.",
        size=11,
        color=_TEXT,
    )


def slide_14_offer(prs):
    """The offer: four-tier pricing table + annual prepay + not-discounted note."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "The Founding Offer",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "50% off year one. Annual prepay stacks: pay 10 months, get 12.",
        size=14,
        color=_MUTED,
    )

    tx, ty, tw = Inches(0.55), Inches(1.45), Inches(12.2)
    tbl = s.shapes.add_table(5, 4, tx, ty, tw, Inches(3.1)).table
    widths = [Inches(2.9), Inches(3.2), Inches(3.2), Inches(2.9)]
    for i, wv in enumerate(widths):
        tbl.columns[i].width = wv
    header = ["Tier", "List (UGX/mo)", "Founding (UGX/mo)", "Annual saving"]
    for j, htxt in enumerate(header):
        c = tbl.cell(0, j)
        c.text = htxt
        c.fill.solid()
        c.fill.fore_color.rgb = _NAVY
        for p in c.text_frame.paragraphs:
            p.font.bold = True
            p.font.size = Pt(14)
            p.font.color.rgb = _WHITE
            p.alignment = PP_ALIGN.CENTER
    data = [
        ["Starter", "250,000", "125,000", "1,500,000"],
        ["Growth", "600,000", "300,000", "3,600,000"],
        ["Professional", "1,200,000", "600,000", "7,200,000"],
        ["Enterprise", "Custom", "Custom", "Negotiated"],
    ]
    for i, row in enumerate(data, start=1):
        for j, val in enumerate(row):
            c = tbl.cell(i, j)
            c.text = val
            c.fill.solid()
            c.fill.fore_color.rgb = _WHITE if i % 2 == 1 else RGBColor(0xF0, 0xF0, 0xEC)
            for p in c.text_frame.paragraphs:
                p.font.size = Pt(13)
                p.font.color.rgb = _TEXT
                p.alignment = PP_ALIGN.CENTER
                if j == 2:
                    p.font.bold = True
                    p.font.color.rgb = _GREEN

    note_y = ty + Inches(3.3)
    _card(s, Inches(0.55), note_y, Inches(12.2), Inches(1.1), fill=_CREAM, line=_GOLD, radius=0.06)
    _box(
        s,
        Inches(0.75),
        note_y + Inches(0.15),
        Inches(4.0),
        Inches(0.35),
        "Annual prepay, worked out",
        size=13,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.75),
        note_y + Inches(0.55),
        Inches(11.8),
        Inches(0.5),
        "Starter: 1,250,000 UGX for the full year (41,667/mo effective).   Growth: 3,000,000.   Professional: 6,000,000.",
        size=11,
        color=_TEXT,
    )

    _box(
        s,
        Inches(0.55),
        note_y + Inches(1.3),
        Inches(12.2),
        Inches(0.8),
        "Not discounted: implementation services, SMS bundles, extra seats, extra branches, extra storage, priority support.",
        size=11,
        color=_MUTED,
        italic=True,
        align=PP_ALIGN.CENTER,
    )


def slide_15_trade(prs):
    """Two-column mutual value: what they get, what we get."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "The Trade",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Not a discount. An exchange. Both sides give something real.",
        size=14,
        color=_MUTED,
    )

    lx, ly, lw, lh = Inches(0.55), Inches(1.5), Inches(5.9), Inches(4.6)
    _card(s, lx, ly, lw, lh, fill=_BLUE_LT, line=_BLUE_BD, radius=0.06)
    _box(
        s,
        lx + Inches(0.25),
        ly + Inches(0.15),
        lw - Inches(0.5),
        Inches(0.4),
        "What you get",
        size=18,
        color=_NAVY,
        bold=True,
    )
    _bullets(
        s,
        lx + Inches(0.25),
        ly + Inches(0.7),
        lw - Inches(0.5),
        lh - Inches(0.85),
        [
            "50% off monthly for 12 months",
            "Annual prepay stacks on top",
            "Direct roadmap access",
            "Named product contact",
            "Up to 20% off year 2",
            "Split-cancel if we fail materially",
        ],
        size=12,
        gap=8,
    )

    rx = Inches(6.85)
    _card(s, rx, ly, lw, lh, fill=_GREEN_LT, line=_GREEN_BD, radius=0.06)
    _box(
        s,
        rx + Inches(0.25),
        ly + Inches(0.15),
        lw - Inches(0.5),
        Inches(0.4),
        "What we get",
        size=18,
        color=_GREEN,
        bold=True,
    )
    _bullets(
        s,
        rx + Inches(0.25),
        ly + Inches(0.7),
        lw - Inches(0.5),
        lh - Inches(0.85),
        [
            "12 months of your business",
            "Up to 6 reference calls per year",
            "One case study at month 6",
            "Honest product feedback",
            "A referenceable relationship",
            "Not a churned logo",
        ],
        size=12,
        gap=8,
    )

    _box(
        s,
        Inches(0.55),
        Inches(6.45),
        Inches(12.2),
        Inches(0.55),
        "If the right column does not feel fair, we should not do this.",
        size=18,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_16_who(prs):
    """Two columns: qualifies if / not right if, plus risk disclosure strip."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Who We Want",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Ten SACCOs that fit four criteria. Here is the honest trade-off.",
        size=14,
        color=_MUTED,
    )

    lx, ly, lw, lh = Inches(0.55), Inches(1.5), Inches(5.9), Inches(3.4)
    _card(s, lx, ly, lw, lh, fill=_GREEN_LT, line=_GREEN_BD, radius=0.06)
    _box(
        s,
        lx + Inches(0.2),
        ly + Inches(0.15),
        lw - Inches(0.4),
        Inches(0.4),
        "Qualifies if",
        size=18,
        color=_GREEN,
        bold=True,
    )
    _bullets(
        s,
        lx + Inches(0.2),
        ly + Inches(0.65),
        lw - Inches(0.4),
        lh - Inches(0.8),
        [
            "1-1,500 members, manual or legacy",
            "You can commit for 12 months",
            "Up to 2 reference calls per quarter",
            "One case study at month 6",
            "You value integrity over cheapest price",
        ],
        size=12,
        gap=8,
    )

    rx = Inches(6.85)
    _card(s, rx, ly, lw, lh, fill=RGBColor(0xF5, 0xE8, 0xE8), line=_RED, radius=0.06)
    _box(
        s,
        rx + Inches(0.2),
        ly + Inches(0.15),
        lw - Inches(0.4),
        Inches(0.4),
        "Not right if",
        size=18,
        color=_RED,
        bold=True,
    )
    _bullets(
        s,
        rx + Inches(0.2),
        ly + Inches(0.65),
        lw - Inches(0.4),
        lh - Inches(0.8),
        [
            "You need 10 years of references",
            "You want a 30-day trial",
            "Price is your only differentiator",
            "You are not ready to commit",
            "You want a system nobody can audit",
        ],
        size=12,
        gap=8,
    )

    risk_y = ly + lh + Inches(0.25)
    _card(
        s,
        Inches(0.55),
        risk_y,
        Inches(12.2),
        Inches(1.55),
        fill=RGBColor(0xF4, 0xF4, 0xF4),
        line=_GRAY_BD,
        radius=0.06,
    )
    _box(
        s,
        Inches(0.75),
        risk_y + Inches(0.15),
        Inches(11.8),
        Inches(0.4),
        "The honest part",
        size=14,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.75),
        risk_y + Inches(0.6),
        Inches(11.8),
        Inches(0.85),
        "You are signing with a vendor who has not yet proven themselves at scale. That is the point. Founding customers get a lower price precisely because they are taking a real risk. If that is not how you want to buy software, standard list pricing is available today, and we hope to be on your shortlist in two years.",
        size=11,
        color=_TEXT,
        italic=True,
    )


def slide_17_reference(prs):
    """Reference obligations: what a call is, what you can decline, what we never ask."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Reference Obligations, In Detail",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "The most-scrutinised section. Here is exactly what it means.",
        size=14,
        color=_MUTED,
    )

    cols = [
        (
            "WHAT IT IS",
            [
                "30 minutes, scheduled 2 weeks ahead",
                "Named prospect we vetted",
                "You talk to them, not to us",
                "Their feedback, not our script",
            ],
            _BLUE_LT,
            _BLUE_BD,
            _NAVY,
        ),
        (
            "WHAT YOU CAN DECLINE",
            [
                "Any single call - no breach",
                "Prospects outside your tier",
                "Specific financial details",
                "Calls after a bad support month",
            ],
            _GREEN_LT,
            _GREEN_BD,
            _GREEN,
        ),
        (
            "WHAT WE NEVER ASK",
            [
                "Marketing in your name",
                "Calls after an incident you are upset about",
                "More than 6 calls per year",
                "Any data beyond product experience",
            ],
            RGBColor(0xF5, 0xE8, 0xE8),
            _RED,
            _RED,
        ),
    ]
    x0, y0 = Inches(0.55), Inches(1.5)
    cw, ch = Inches(4.0), Inches(3.4)
    gap = Inches(0.15)
    for i, (title, items, fill, border, textcolor) in enumerate(cols):
        cx = x0 + i * (cw + gap)
        _card(s, cx, y0, cw, ch, fill=fill, line=border, radius=0.06)
        _box(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.15),
            cw - Inches(0.4),
            Inches(0.4),
            title,
            size=13,
            color=textcolor,
            bold=True,
        )
        _bullets(
            s,
            cx + Inches(0.2),
            y0 + Inches(0.65),
            cw - Inches(0.4),
            ch - Inches(0.8),
            items,
            size=11,
            gap=7,
        )

    anon_y = y0 + ch + Inches(0.25)
    _card(s, Inches(0.55), anon_y, Inches(12.2), Inches(1.4), fill=_CREAM, line=_GOLD, radius=0.06)
    _box(
        s,
        Inches(0.75),
        anon_y + Inches(0.13),
        Inches(6.0),
        Inches(0.35),
        "Anonymity option",
        size=14,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.75),
        anon_y + Inches(0.55),
        Inches(11.8),
        Inches(0.7),
        "If you would rather not have your SACCO name used publicly, you can speak as a 400-member SACCO on Growth tier without naming yourself. The prospect gets the reality check; you keep privacy.",
        size=11,
        color=_TEXT,
    )


def slide_18_journey(prs):
    """12-month journey: horizontal timeline with 7 milestones."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "The 12-Month Journey",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Not aspirational. This is the schedule we commit to.",
        size=14,
        color=_MUTED,
    )

    line = s.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(1.0), Inches(3.7), Inches(11.3), Inches(0.08)
    )
    line.fill.solid()
    line.fill.fore_color.rgb = _NAVY
    line.line.fill.background()

    milestones = [
        ("M0", "Signed", "Kickoff in 7 days"),
        ("M1", "Live", "Data migrated"),
        ("M2", "First close", "Reconciled vs manual"),
        ("M3", "First call", "Prospect introduced"),
        ("M6", "Case study", "Jointly approved"),
        ("M9", "Mid-review", "Roadmap influence"),
        ("M12", "Renewal", "No surprises"),
    ]
    for i, (label, title, desc) in enumerate(milestones):
        center_in = 1.0 + i * (11.3 / 6.0)
        circ_left = Inches(center_in - 0.3)
        circ = s.shapes.add_shape(MSO_SHAPE.OVAL, circ_left, Inches(3.4), Inches(0.6), Inches(0.6))
        circ.fill.solid()
        circ.fill.fore_color.rgb = _NAVY
        circ.line.color.rgb = _GOLD
        circ.line.width = Pt(2)
        _box(
            s,
            circ_left,
            Inches(3.48),
            Inches(0.6),
            Inches(0.5),
            label,
            size=12,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            Inches(center_in - 0.9),
            Inches(4.15),
            Inches(1.8),
            Inches(0.35),
            title,
            size=13,
            color=_NAVY,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            Inches(center_in - 0.9),
            Inches(4.5),
            Inches(1.8),
            Inches(1.1),
            desc,
            size=10,
            color=_TEXT,
            align=PP_ALIGN.CENTER,
        )

    _box(
        s,
        Inches(0.55),
        Inches(6.55),
        Inches(12.2),
        Inches(0.55),
        "Month 13 onward: standard list price. Your founding relationship matures into an ordinary one.",
        size=13,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_19_worked(prs):
    """Two fictional composites: what founding economics look like."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Worked Examples",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Two illustrative composites, not actual customers.",
        size=14,
        color=_MUTED,
    )

    cases = [
        (
            "Case A - Small SACCO",
            "Wakiso, 120 members, 1 branch, 2 staff.",
            [
                "Tier: Starter",
                "Standard: 250k x 12 = 3,000,000/yr",
                "Founding: 125k x 10 = 1,250,000",
                "Savings: 1,750,000 UGX",
                "= 1-3 avoided UMRA penalties",
            ],
        ),
        (
            "Case B - Growing SACCO",
            "Mbarara, 800 members, 4 branches, 12 staff.",
            [
                "Tier: Growth",
                "Standard: 600k x 12 = 7,200,000/yr",
                "Founding: 300k x 10 = 3,000,000",
                "Savings: 4,200,000 UGX",
                "= cost of 1 audit finding",
            ],
        ),
    ]
    x0, y0 = Inches(0.55), Inches(1.5)
    cw, ch = Inches(6.0), Inches(4.0)
    gap = Inches(0.2)
    for i, (title, desc, items) in enumerate(cases):
        cx = x0 + i * (cw + gap)
        _card(s, cx, y0, cw, ch, fill=_WHITE, line=_GRAY_BD, radius=0.06)
        _box(
            s,
            cx + Inches(0.25),
            y0 + Inches(0.2),
            cw - Inches(0.5),
            Inches(0.4),
            title,
            size=17,
            color=_NAVY,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.25),
            y0 + Inches(0.65),
            cw - Inches(0.5),
            Inches(0.5),
            desc,
            size=11,
            color=_MUTED,
            italic=True,
        )
        _bullets(
            s,
            cx + Inches(0.25),
            y0 + Inches(1.25),
            cw - Inches(0.5),
            ch - Inches(1.4),
            items,
            size=12,
            gap=8,
        )

    _box(
        s,
        Inches(0.55),
        Inches(6.1),
        Inches(12.2),
        Inches(0.5),
        "In both cases the founding price is less than the annual cost of the event the software prevents.",
        size=15,
        color=_GOLD,
        bold=True,
        align=PP_ALIGN.CENTER,
    )


def slide_20_faq(prs):
    """Six questions in a 2x3 card grid, one-line answers."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "Questions, Answered Honestly",
        size=34,
        color=_NAVY,
        bold=True,
    )

    qa = [
        ("If a call goes badly?", "We deserved it. We do not ask for the next one that month."),
        (
            "Can we stay anonymous?",
            "Yes. Speak as a 400-member SACCO on Growth tier without naming.",
        ),
        ("Leave before month 12?", "Remaining commitment due. Except if we failed materially."),
        ("At renewal?", "List price from month 13. Up to 20% off year 2 if fulfilled."),
        ("Outgrow our tier?", "Upgrade at the FOUNDING rate. 50% travels with you."),
        (
            "Personal guarantee?",
            "No. Standard commercial commitment. Dissolves if your SACCO does.",
        ),
    ]
    x0, y0 = Inches(0.55), Inches(1.15)
    cw, ch = Inches(4.0), Inches(2.35)
    gapx, gapy = Inches(0.15), Inches(0.15)
    for i, (q, a) in enumerate(qa):
        col = i % 3
        row = i // 3
        cx = x0 + col * (cw + gapx)
        cy = y0 + row * (ch + gapy)
        _card(s, cx, cy, cw, ch, fill=_WHITE, line=_GRAY_BD, radius=0.06)
        _box(
            s,
            cx + Inches(0.2),
            cy + Inches(0.15),
            cw - Inches(0.4),
            Inches(0.55),
            q,
            size=13,
            color=_NAVY,
            bold=True,
        )
        _box(
            s,
            cx + Inches(0.2),
            cy + Inches(0.75),
            cw - Inches(0.4),
            Inches(1.4),
            a,
            size=10,
            color=_TEXT,
        )

    _box(
        s,
        Inches(0.55),
        Inches(6.65),
        Inches(12.2),
        Inches(0.4),
        "Eight more detailed answers in the full one-pager document.",
        size=11,
        color=_MUTED,
        align=PP_ALIGN.CENTER,
    )


def slide_21_counter(prs):
    """10 of 10 available -- ten circles, big seat counter."""
    s = _new(prs)
    _bg(s, _NAVY)
    _box(
        s,
        Inches(0.8),
        Inches(0.6),
        Inches(11.7),
        Inches(1.2),
        "10 of 10 available",
        size=76,
        color=_WHITE,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        Inches(0.8),
        Inches(2.2),
        Inches(11.7),
        Inches(0.5),
        "Founding seats, capped at ten SACCOs.  Once the tenth signs, list prices apply.",
        size=18,
        color=_GOLD,
        align=PP_ALIGN.CENTER,
    )

    d = Inches(0.85)
    gap = Inches(0.2)
    total = 10 * d + 9 * gap
    sx = int((_W - total) / 2)
    cy = Inches(4.3)
    for i in range(10):
        cx = sx + i * (d + gap)
        circ = s.shapes.add_shape(MSO_SHAPE.OVAL, cx, cy, d, d)
        circ.fill.solid()
        circ.fill.fore_color.rgb = _WHITE
        circ.line.color.rgb = _GOLD
        circ.line.width = Pt(2.5)

    _box(
        s,
        Inches(0.8),
        Inches(5.9),
        Inches(11.7),
        Inches(0.45),
        "Counter updated live as founding customers sign.",
        size=13,
        color=_GOLD,
        align=PP_ALIGN.CENTER,
    )


def slide_22_apply(prs):
    """Three-step application flow + contact footer."""
    s = _new(prs)
    _bg(s, _OFF_WHITE)
    _box(
        s,
        Inches(0.6),
        Inches(0.3),
        Inches(12.1),
        Inches(0.5),
        "How to Apply",
        size=34,
        color=_NAVY,
        bold=True,
    )
    _box(
        s,
        Inches(0.6),
        Inches(0.85),
        Inches(12.1),
        Inches(0.4),
        "Three steps. No forms, no sales funnel.",
        size=14,
        color=_MUTED,
    )

    steps = [
        (
            "1",
            "Reply with your tier",
            "Email us the tier you want - Starter, Growth, or Professional. One sentence about your SACCO.",
        ),
        (
            "2",
            "30-minute discovery call",
            "We understand your workflow, calendar, support expectations. No pitch on this call.",
        ),
        (
            "3",
            "Sign and go live",
            "Twelve-month commitment, 50% off, reference obligations. Standard MSA. No gotchas.",
        ),
    ]
    y = Inches(1.6)
    for num, title, body in steps:
        circ = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(0.75), y, Inches(0.9), Inches(0.9))
        circ.fill.solid()
        circ.fill.fore_color.rgb = _NAVY
        circ.line.fill.background()
        _box(
            s,
            Inches(0.75),
            y + Inches(0.1),
            Inches(0.9),
            Inches(0.75),
            num,
            size=32,
            color=_WHITE,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
        _box(
            s,
            Inches(1.9),
            y + Inches(0.05),
            Inches(10.5),
            Inches(0.45),
            title,
            size=19,
            color=_NAVY,
            bold=True,
        )
        _box(
            s, Inches(1.9), y + Inches(0.55), Inches(10.5), Inches(0.6), body, size=13, color=_TEXT
        )
        y = y + Inches(1.5)

    _card(
        s,
        Inches(0.55),
        Inches(6.15),
        Inches(12.2),
        Inches(1.15),
        fill=_NAVY,
        line=_GOLD,
        radius=0.06,
    )
    _box(
        s,
        Inches(0.75),
        Inches(6.28),
        Inches(11.8),
        Inches(0.4),
        "founders@sacco-mis.example   -   Subject: Founding Customer Enquiry   -   One business day reply",
        size=13,
        color=_WHITE,
        bold=True,
        align=PP_ALIGN.CENTER,
    )
    _box(
        s,
        Inches(0.75),
        Inches(6.75),
        Inches(11.8),
        Inches(0.4),
        "Jamii Sacco MIS  |  Kampala, Uganda  |  Offer expires 2026-12-31",
        size=12,
        color=_GOLD,
        align=PP_ALIGN.CENTER,
    )


def main():
    """Build 22-slide founding customer deck: product-first, offer-second."""
    prs = Presentation()
    prs.slide_width = _W
    prs.slide_height = _H
    slide_01_title(prs)
    slide_02_glance(prs)
    slide_03_core(prs)
    slide_04_money_flow(prs)
    slide_05_multibranch(prs)
    slide_06_returns(prs)
    slide_07_dsr(prs)
    slide_08_anomaly(prs)
    slide_09_security(prs)
    slide_10_gov(prs)
    slide_11_focus(prs)
    slide_12_growth(prs)
    slide_13_impl(prs)
    slide_14_offer(prs)
    slide_15_trade(prs)
    slide_16_who(prs)
    slide_17_reference(prs)
    slide_18_journey(prs)
    slide_19_worked(prs)
    slide_20_faq(prs)
    slide_21_counter(prs)
    slide_22_apply(prs)
    repo_root = Path(__file__).resolve().parent.parent.parent
    out = repo_root / "docs" / "sales" / "Founding_Customer_Program.pptx"
    prs.save(str(out))
    print("Wrote " + str(out))


if __name__ == "__main__":
    main()
