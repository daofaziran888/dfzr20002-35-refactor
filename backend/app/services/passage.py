"""家具配置通行核验：通行单、车道预约、卸货位占位和核验回执的共用领域逻辑。

设计要点：
- 家具配置的登记与确认共用同一份“数量 + 占用位置展位关系”校验；
- 通行核验把同一张通行单的预约拆成内道 / 外道两条互不干扰的车道，
  并生成一份回执，搭建进度直接复用该回执安排门口作业；
- 占位记录冻结“当时对应的展位 + 家具 + 班组”，撤回时只释放确实不再使用的位置；
- 外道申请要么拿到新时段，要么因原通行单仍占用外道而进入“等待原通行单缩减”。

内部表（passage_ticket / passage_reservation / loading_bay / passage_receipt /
passage_occupancy / lane_application）由 MemoryStore 单独持有，不进入 18 个业务模块清单。
"""
from __future__ import annotations

import time
from typing import Any

from app.store import store

LANE_INNER = "内道"
LANE_OUTER = "外道"
LANES = (LANE_INNER, LANE_OUTER)

RES_PENDING = "待进门"
RES_ENTERED = "已进门"
RES_REDUCED = "已缩减"
RES_WITHDRAWN = "已撤回"
RES_RETURNED = "已退回"
ACTIVE_RESERVATION_STATUSES = {RES_PENDING, RES_ENTERED, RES_REDUCED}

TICKET_ISSUED = "已发单"
TICKET_ENTERED = "已进门"
TICKET_REDUCED = "已缩减"
TICKET_CLOSED = "已完成"

BAY_FREE = "空闲"
BAY_OCCUPIED = "已占用"
BAY_RESERVED = "已预留"

APPLICATION_WAITING = "等待原通行单缩减"
APPLICATION_GRANTED = "已取得新时段"

CABINET_KEYWORD = "展示柜"


# ---------- 家具“数量 + 占用位置展位关系”统一校验 ----------

def parse_furniture_quantity(raw: Any) -> tuple[int | None, str | None]:
    """解析家具数量需求，返回 (数量, 错误)。错误口径与原数量校验保持一致。"""
    try:
        quantity = int(str(raw if raw is not None else "0").strip())
    except (ValueError, AttributeError, TypeError):
        return None, "数量需求格式不正确"
    if quantity <= 0:
        return None, "数量需求必须大于0"
    return quantity, None


def resolve_furniture_booth(container: dict[str, Any]) -> tuple[str, dict[str, Any] | None, str | None]:
    """解析家具占用位置里的展位关系，返回 (展位编号, 展位记录, 错误)。"""
    remark = str(container.get("备注说明", "") or "").strip()
    if not remark or not remark.startswith("BOOT-"):
        return "", None, None
    booth = store.find_booth(remark)
    if booth is None:
        return remark, None, f"展位 {remark} 不存在，请先登记展位"
    return remark, booth, None


def validate_furniture_position(container: dict[str, Any]) -> list[str]:
    """登记与确认共用的位置校验：数量合法 + 占位展位存在。"""
    errors: list[str] = []
    _, quantity_error = parse_furniture_quantity(container.get("数量需求"))
    if quantity_error:
        errors.append(quantity_error)
    _, _, booth_error = resolve_furniture_booth(container)
    if booth_error:
        errors.append(booth_error)
    return errors


# ---------- 内部小工具 ----------

def _now() -> float:
    return time.time()


def _format_time(timestamp: float | None) -> str:
    if not timestamp:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(timestamp)))


def _ticket(ticket_id: int) -> dict[str, Any] | None:
    return store.passage_find("passage_ticket", ticket_id)


def _bay(bay_no: str | None) -> dict[str, Any] | None:
    if not bay_no:
        return None
    for row in store.passage_rows("loading_bay"):
        if str(row.get("卸货位编号", "")) == str(bay_no):
            return row
    return None


def _bay_for_lane(lane: str, bay_no: str | None = None) -> dict[str, Any] | None:
    for row in store.passage_rows("loading_bay"):
        if str(row.get("车道", "")) != lane:
            continue
        if bay_no and str(row.get("卸货位编号", "")) != str(bay_no):
            continue
        return row
    return None


def _is_active(reservation: dict[str, Any]) -> bool:
    return str(reservation.get("状态", "")) in ACTIVE_RESERVATION_STATUSES


def _reservations(*, ticket_id: int | None = None, furniture_id: int | None = None,
                  booth_no: str | None = None, lane: str | None = None,
                  active_only: bool = True) -> list[dict[str, Any]]:
    rows = list(store.passage_rows("passage_reservation"))
    if ticket_id is not None:
        rows = [r for r in rows if int(r.get("ticket_id", 0)) == int(ticket_id)]
    if furniture_id is not None:
        rows = [r for r in rows if int(r.get("furniture_id", 0) or 0) == int(furniture_id)]
    if booth_no is not None:
        rows = [r for r in rows if str(r.get("展位", "")) == booth_no]
    if lane is not None:
        rows = [r for r in rows if str(r.get("车道", "")) == lane]
    if active_only:
        rows = [r for r in rows if _is_active(r)]
    return rows


def _reservation_summary(reservation: dict[str, Any]) -> dict[str, Any]:
    ticket = _ticket(int(reservation.get("ticket_id", 0) or 0))
    return {
        "id": reservation.get("id"),
        "通行单号": ticket.get("通行单号", "") if ticket else "",
        "申请班组": ticket.get("申请班组", "") if ticket else "",
        "家具类型": reservation.get("家具类型", ""),
        "数量": reservation.get("数量", 0),
        "展位": reservation.get("展位", ""),
        "车道": reservation.get("车道", ""),
        "卸货位": reservation.get("卸货位", ""),
        "预约时段": reservation.get("预约时段", ""),
        "状态": reservation.get("状态", ""),
        "家具登记编号": reservation.get("家具登记编号", ""),
        "占位时刻": _format_time(reservation.get("占位时刻")),
        "撤回时刻": _format_time(reservation.get("撤回时刻")),
    }


def _active_on_bay(bay_no: str, *, exclude_reservation_id: int | None = None) -> list[dict[str, Any]]:
    rows = [r for r in _reservations() if str(r.get("卸货位", "")) == str(bay_no)]
    if exclude_reservation_id is not None:
        rows = [r for r in rows if int(r.get("id", 0)) != int(exclude_reservation_id)]
    return rows


def _occupancy_rows(bay_no: str) -> list[dict[str, Any]]:
    return [h for h in store.passage_rows("passage_occupancy")
            if str(h.get("卸货位", "")) == str(bay_no)]


def _close_occupancy(bay_no: str, reason: str, released_to: str = "") -> dict[str, Any] | None:
    for entry in reversed(_occupancy_rows(bay_no)):
        if entry.get("释放时刻") is None:
            entry["释放时刻"] = _now()
            entry["释放原因"] = reason
            entry["释放给"] = released_to
            return entry
    return None


def _record_event(action: str, *, ticket: dict[str, Any] | None = None,
                  booth_no: str = "", extra: dict[str, Any] | None = None) -> None:
    payload = {
        "ticket_no": ticket.get("通行单号", "") if ticket else "",
        "booth_no": booth_no or (ticket.get("目标展位", "") if ticket else ""),
    }
    if extra:
        payload.update(extra)
    store.event_log.record(
        module="furniture",
        entry_id=int(ticket.get("id", 0)) if ticket else 0,
        action=action,
        extra=payload,
    )


# ---------- 车道拆分与冲突 ----------

def _lane_conflicts(reservations: list[dict[str, Any]]) -> list[str]:
    conflicts: list[str] = []

    by_bay: dict[str, list[dict[str, Any]]] = {}
    for reservation in reservations:
        by_bay.setdefault(str(reservation.get("卸货位", "")), []).append(reservation)
    for bay_no, rows in by_bay.items():
        if len(rows) > 1:
            names = "、".join(str(r.get("家具类型", "")) for r in rows)
            conflicts.append(f"卸货位 {bay_no} 同时被 {names} 占用，同一卸货位只能保留一件家具")

    by_furniture: dict[str, set[str]] = {}
    for reservation in reservations:
        key = str(reservation.get("家具登记编号", "") or reservation.get("furniture_id", ""))
        by_furniture.setdefault(key, set()).add(str(reservation.get("卸货位", "")))
    for key, bays in by_furniture.items():
        if len(bays) > 1:
            conflicts.append(f"同一展示柜不可占两个卸货位：{key} 出现在 {'、'.join(sorted(bays))}")

    for reservation in reservations:
        bay = _bay(str(reservation.get("卸货位", "")))
        if bay is None:
            conflicts.append(f"卸货位 {reservation.get('卸货位', '')} 不存在")
        elif str(bay.get("车道", "")) != str(reservation.get("车道", "")):
            conflicts.append(
                f"卸货位 {bay.get('卸货位编号', '')} 属于{bay.get('车道', '')}，"
                f"与家具 {reservation.get('家具类型', '')} 预约的{reservation.get('车道', '')}不一致"
            )

    return conflicts


def _cabinet_double_occupancy() -> list[str]:
    """检查同一件展示柜是否同时占了两个卸货位（跨通行单）。"""
    cabinets: dict[str, set[str]] = {}
    for reservation in _reservations():
        if CABINET_KEYWORD not in str(reservation.get("家具类型", "")):
            continue
        key = str(reservation.get("家具登记编号", "") or reservation.get("furniture_id", ""))
        cabinets.setdefault(key, set()).add(str(reservation.get("卸货位", "")))
    conflicts: list[str] = []
    for key, bays in cabinets.items():
        if len(bays) > 1:
            conflicts.append(f"同一展示柜不可占两个卸货位：{key} 出现在 {'、'.join(sorted(bays))}")
    return conflicts


def split_lanes(ticket_id: int) -> dict[str, Any]:
    """按车道拆分通行单预约，展柜走内道、展示桌留在外道，两条车道互不影响。"""
    ticket = _ticket(ticket_id)
    if ticket is None:
        return {"ok": False, "reason": f"通行单 {ticket_id} 不存在", "lanes": {}, "conflicts": []}

    reservations = _reservations(ticket_id=ticket_id)
    if not reservations:
        return {"ok": False, "reason": f"通行单 {ticket.get('通行单号', '')} 没有可拆分的预约",
                "ticket": ticket, "lanes": {}, "conflicts": []}

    lanes: dict[str, dict[str, Any]] = {}
    for lane in LANES:
        bay = _bay_for_lane(lane)
        lane_reservations = [r for r in reservations if str(r.get("车道", "")) == lane]
        lanes[lane] = {
            "车道": lane,
            "卸货位": bay.get("卸货位编号", "") if bay else "",
            "卸货位状态": bay.get("状态", "") if bay else "",
            "预约": [_reservation_summary(r) for r in lane_reservations],
            "班组": ticket.get("申请班组", ""),
        }

    conflicts = list(dict.fromkeys(_lane_conflicts(reservations) + _cabinet_double_occupancy()))
    return {
        "ok": not conflicts,
        "reason": "；".join(conflicts),
        "ticket": ticket,
        "lanes": lanes,
        "conflicts": conflicts,
    }


# ---------- 占位查询 ----------

def resolve_occupancy(bay_no: str, at_time: float | None = None) -> dict[str, Any] | None:
    """查出某个时刻该卸货位对应的展位、家具和班组（含已释放的历史占位）。"""
    timestamp = float(at_time) if at_time is not None else _now()
    for entry in reversed(_occupancy_rows(bay_no)):
        start = float(entry.get("占位时刻") or 0)
        end = entry.get("释放时刻")
        if start and start <= timestamp and (end is None or timestamp < float(end)):
            return entry
    return None


def loading_bay_occupancy(bay_no: str, at_time: float | None = None) -> dict[str, Any]:
    """卸货位当前占位 + 历史占位，明确当时对应哪个展位、哪件家具。"""
    bay = _bay(bay_no)
    if bay is None:
        return {"ok": False, "reason": f"卸货位 {bay_no} 不存在", "卸货位": bay_no}
    current_rows = _active_on_bay(bay_no)
    current = resolve_occupancy(bay_no, at_time) if at_time is not None else None
    if at_time is None and current_rows:
        reservation = current_rows[0]
        ticket = _ticket(int(reservation.get("ticket_id", 0) or 0))
        current = {
            "卸货位": bay_no,
            "展位": reservation.get("展位", ""),
            "家具类型": reservation.get("家具类型", ""),
            "家具登记编号": reservation.get("家具登记编号", ""),
            "数量": reservation.get("数量", 0),
            "班组": ticket.get("申请班组", "") if ticket else "",
            "通行单号": ticket.get("通行单号", "") if ticket else "",
            "占位时刻": _format_time(reservation.get("占位时刻")),
            "释放时刻": "",
        }
    return {
        "ok": True,
        "卸货位": bay,
        "占用": bool(current_rows),
        "当前占位": current,
        "冲突": _lane_conflicts(current_rows) if len(current_rows) > 1 else [],
        "历史占位": [_format_occupancy(h) for h in _occupancy_rows(bay_no)],
    }


def _format_occupancy(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "卸货位": entry.get("卸货位", ""),
        "展位": entry.get("展位", ""),
        "家具类型": entry.get("家具类型", ""),
        "家具登记编号": entry.get("家具登记编号", ""),
        "数量": entry.get("数量", 0),
        "班组": entry.get("班组", ""),
        "通行单号": entry.get("通行单号", ""),
        "占位时刻": _format_time(entry.get("占位时刻")),
        "释放时刻": _format_time(entry.get("释放时刻")),
        "释放原因": entry.get("释放原因", ""),
        "释放给": entry.get("释放给", ""),
    }


def _latest_application(bay_no: str, *, statuses: set[str] | None = None,
                        group: str | None = None) -> dict[str, Any] | None:
    rows = [a for a in store.passage_rows("lane_application")
            if str(a.get("卸货位", "")) == str(bay_no)]
    if statuses is not None:
        rows = [a for a in rows if str(a.get("状态", "")) in statuses]
    if group is not None:
        rows = [a for a in rows if str(a.get("申请班组", "")) == group]
    return rows[-1] if rows else None


def lane_release_explanation(lane: str) -> dict[str, Any]:
    """解释某条车道当前归谁使用 / 外道究竟释放给了谁。家具与搭建进度两个入口共用。"""
    bay = _bay_for_lane(lane)
    if bay is None:
        return {"车道": lane, "卸货位": "", "状态": "不存在",
                "说明": f"{lane}没有登记卸货位", "释放给": ""}
    bay_no = str(bay.get("卸货位编号", ""))
    occupants = _active_on_bay(bay_no)
    if occupants:
        reservation = occupants[0]
        ticket = _ticket(int(reservation.get("ticket_id", 0) or 0))
        return {
            "车道": lane,
            "卸货位": bay_no,
            "状态": "占用中",
            "展位": reservation.get("展位", ""),
            "家具类型": reservation.get("家具类型", ""),
            "家具登记编号": reservation.get("家具登记编号", ""),
            "班组": ticket.get("申请班组", "") if ticket else "",
            "通行单号": ticket.get("通行单号", "") if ticket else "",
            "释放给": "",
            "说明": (
                f"{lane}（{bay_no}）仍由 {ticket.get('申请班组', '') if ticket else ''} 的"
                f" {reservation.get('家具类型', '')}（展位 {reservation.get('展位', '')}）占用，"
                f"需等待原通行单 {ticket.get('通行单号', '') if ticket else ''} 缩减"
            ),
        }

    granted = _latest_application(bay_no, statuses={APPLICATION_GRANTED})
    last_release = None
    for entry in reversed(_occupancy_rows(bay_no)):
        if entry.get("释放时刻"):
            last_release = entry
            break

    released_to = granted.get("申请班组", "") if granted else ""
    if granted:
        explanation = (
            f"{lane}（{bay_no}）已由 {last_release.get('班组', '') if last_release else ''} 的"
            f" {last_release.get('家具类型', '') if last_release else ''} 释放给 {released_to}，"
            f"取得新时段 {granted.get('取得时段', '')}"
        )
    elif last_release:
        explanation = (
            f"{lane}（{bay_no}）已释放，目前空闲"
            f"（原 {last_release.get('班组', '')} 的 {last_release.get('家具类型', '')}）"
        )
    else:
        explanation = f"{lane}（{bay_no}）空闲，暂无占位记录"

    return {
        "车道": lane,
        "卸货位": bay_no,
        "状态": "已释放" if (granted or last_release) else "空闲",
        "展位": last_release.get("展位", "") if last_release else "",
        "家具类型": last_release.get("家具类型", "") if last_release else "",
        "家具登记编号": last_release.get("家具登记编号", "") if last_release else "",
        "班组": last_release.get("班组", "") if last_release else "",
        "通行单号": last_release.get("通行单号", "") if last_release else "",
        "释放给": released_to,
        "取得时段": granted.get("取得时段", "") if granted else "",
        "说明": explanation,
    }


def lane_owner(lane: str) -> dict[str, Any]:
    """返回车道当前实际持有者（含释放去向）。"""
    return lane_release_explanation(lane)


# ---------- 通行核验回执 ----------

def _receipt_for_ticket(ticket_id: int) -> dict[str, Any] | None:
    for receipt in reversed(store.passage_rows("passage_receipt")):
        if int(receipt.get("ticket_id", 0)) == int(ticket_id) and receipt.get("状态") == "已核验":
            return receipt
    return None


def _lane_assignments(ticket: dict[str, Any]) -> dict[str, Any]:
    reservations = _reservations(ticket_id=int(ticket.get("id", 0)))
    assignments: dict[str, list[dict[str, Any]]] = {lane: [] for lane in LANES}
    for reservation in reservations:
        lane = str(reservation.get("车道", ""))
        assignments.setdefault(lane, []).append({
            "家具类型": reservation.get("家具类型", ""),
            "家具登记编号": reservation.get("家具登记编号", ""),
            "数量": reservation.get("数量", 0),
            "展位": reservation.get("展位", ""),
            "卸货位": reservation.get("卸货位", ""),
            "预约时段": reservation.get("预约时段", ""),
            "预约状态": reservation.get("状态", ""),
        })
    return assignments


def _bay_assignments(ticket: dict[str, Any]) -> dict[str, Any]:
    reservations = _reservations(ticket_id=int(ticket.get("id", 0)))
    return {str(r.get("卸货位", "")): {
        "家具类型": r.get("家具类型", ""),
        "家具登记编号": r.get("家具登记编号", ""),
        "展位": r.get("展位", ""),
        "班组": ticket.get("申请班组", ""),
    } for r in reservations}


def _gate_operations(ticket: dict[str, Any]) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for lane in LANES:
        reservations = _reservations(ticket_id=int(ticket.get("id", 0)), lane=lane)
        if not reservations:
            continue
        bay = _bay_for_lane(lane)
        for reservation in reservations:
            kind = str(reservation.get("家具类型", ""))
            operations.append({
                "车道": lane,
                "卸货位": reservation.get("卸货位", "") or (bay.get("卸货位编号", "") if bay else ""),
                "班组": ticket.get("申请班组", ""),
                "展位": reservation.get("展位", ""),
                "家具类型": kind,
                "家具登记编号": reservation.get("家具登记编号", ""),
                "门岗动作": "展柜继续安装放行" if CABINET_KEYWORD in kind else "卸货进门放行",
                "预约时段": reservation.get("预约时段", ""),
            })
    return operations


def _issue_receipt(ticket: dict[str, Any], *, operator: str = "门口值班") -> dict[str, Any]:
    receipt = _receipt_for_ticket(int(ticket.get("id", 0)))
    now = _now()
    if receipt is None:
        receipt = {
            "id": store.passage_next_id("passage_receipt"),
            "回执单号": "",
            "ticket_id": int(ticket.get("id", 0)),
            "通行单号": ticket.get("通行单号", ""),
            "目标展位": ticket.get("目标展位", ""),
            "申请班组": ticket.get("申请班组", ""),
            "关联进度节点": ticket.get("关联进度节点", ""),
            "节点编号": ticket.get("关联节点编号", ticket.get("节点编号", 0)),
            "状态": "已核验",
            "核验时刻": now,
            "核验人": operator,
        }
        store.passage_rows("passage_receipt").append(receipt)
        receipt["回执单号"] = f"RCPT-{int(receipt['id']):04d}"
    else:
        receipt["核验时刻"] = now
        receipt["核验人"] = operator
    receipt["车道分配"] = _lane_assignments(ticket)
    receipt["卸货位分配"] = _bay_assignments(ticket)
    receipt["门口作业"] = _gate_operations(ticket)
    receipt["说明"] = (
        f"通行单 {ticket.get('通行单号', '')} 已在门口完成通行核验，"
        f"内道交由展柜继续安装，外道按预约进场，两个班组从门口轮流进入"
    )
    return receipt


def confirm_entry(ticket_id: int, *, operator: str = "门口值班") -> dict[str, Any]:
    """现场确认进门：拆车道、登记占位、生成通行核验回执（幂等）。"""
    ticket = _ticket(ticket_id)
    if ticket is None:
        return {"ok": False, "reason": f"通行单 {ticket_id} 不存在"}

    split = split_lanes(ticket_id)
    if not split["ok"]:
        return {"ok": False, "reason": split["reason"], "conflicts": split["conflicts"],
                "ticket": ticket, "lanes": split.get("lanes", {})}

    existing_receipt = _receipt_for_ticket(ticket_id)
    reservations = _reservations(ticket_id=ticket_id)
    if existing_receipt and all(str(r.get("状态", "")) == RES_ENTERED for r in reservations):
        return {
            "ok": True, "idempotent": True,
            "reason": f"通行单 {ticket.get('通行单号', '')} 已完成通行核验",
            "ticket": ticket, "receipt": existing_receipt,
            "lanes": split_lanes(ticket_id)["lanes"],
            "车道说明": {lane: lane_release_explanation(lane) for lane in LANES},
        }

    entered: list[dict[str, Any]] = []
    for reservation in reservations:
        if str(reservation.get("状态", "")) == RES_ENTERED:
            continue
        bay_no = str(reservation.get("卸货位", ""))
        bay = _bay(bay_no)
        if bay is None:
            return {"ok": False, "reason": f"卸货位 {bay_no} 不存在", "ticket": ticket}
        others = _active_on_bay(bay_no, exclude_reservation_id=int(reservation.get("id", 0)))
        if others:
            other = others[0]
            other_ticket = _ticket(int(other.get("ticket_id", 0) or 0))
            return {
                "ok": False, "conflict": True, "ticket": ticket,
                "reason": (
                    f"卸货位 {bay_no} 已被 {other_ticket.get('申请班组', '') if other_ticket else ''}"
                    f" 的 {other.get('家具类型', '')}（展位 {other.get('展位', '')}）占用"
                ),
                "conflicts": [f"卸货位 {bay_no} 占用冲突"],
            }

        now = _now()
        reservation["状态"] = RES_ENTERED
        reservation["占位时刻"] = now
        bay["状态"] = BAY_OCCUPIED
        bay["当前预约"] = reservation.get("id")
        bay["当前展位"] = reservation.get("展位", "")
        bay["当前家具"] = reservation.get("家具类型", "")
        bay["当前家具登记编号"] = reservation.get("家具登记编号", "")
        bay["当前班组"] = ticket.get("申请班组", "")
        bay["当前申请"] = ticket.get("id")
        bay["当前通行单"] = ticket.get("通行单号", "")
        bay["占用时刻"] = now

        history = {
            "id": store.passage_next_id("passage_occupancy"),
            "卸货位": bay_no,
            "展位": reservation.get("展位", ""),
            "家具类型": reservation.get("家具类型", ""),
            "家具登记编号": reservation.get("家具登记编号", ""),
            "数量": reservation.get("数量", 0),
            "预约": reservation.get("id"),
            "班组": ticket.get("申请班组", ""),
            "通行单号": ticket.get("通行单号", ""),
            "占位时刻": now,
            "释放时刻": None,
            "释放原因": "",
            "释放给": "",
        }
        store.passage_rows("passage_occupancy").append(history)
        entered.append(_reservation_summary(reservation))

    ticket["status"] = TICKET_ENTERED
    ticket["进门时刻"] = _now()
    receipt = _issue_receipt(ticket, operator=operator)

    _record_event(
        "通行核验",
        ticket=ticket,
        extra={
            "receipt_no": receipt.get("回执单号", ""),
            "lanes": {lane: [r.get("家具类型") for r in assignments]
                      for lane, assignments in receipt.get("车道分配", {}).items()},
            "entered": [item.get("家具类型") for item in entered],
        },
    )

    return {
        "ok": True,
        "idempotent": False,
        "reason": f"通行单 {ticket.get('通行单号', '')} 已完成通行核验，门口按车道放行",
        "ticket": ticket,
        "receipt": receipt,
        "entered": entered,
        "lanes": split_lanes(ticket_id)["lanes"],
        "车道说明": {lane: lane_release_explanation(lane) for lane in LANES},
    }


def confirm_entry_for_booth(booth_no: str, *, operator: str = "门口值班") -> dict[str, Any]:
    """家具配置入口：按展位找到待核验的通行单并完成通行核验。"""
    tickets = [t for t in store.passage_rows("passage_ticket")
               if str(t.get("目标展位", "")) == booth_no
               and str(t.get("status", "")) in {TICKET_ISSUED, TICKET_ENTERED}]
    if not tickets:
        return {"ok": False, "reason": f"展位 {booth_no} 没有可通行核验的通行单"}
    ticket = tickets[-1]
    return confirm_entry(int(ticket.get("id", 0)), operator=operator)


# ---------- 占位撤回与外道申请 ----------

def _next_time_slot(bay_no: str) -> str:
    used_ends: list[str] = []
    for reservation in store.passage_rows("passage_reservation"):
        if str(reservation.get("卸货位", "")) == str(bay_no):
            slot = str(reservation.get("预约时段", ""))
            if "-" in slot:
                used_ends.append(slot.split("-")[-1].strip())
    for application in store.passage_rows("lane_application"):
        if str(application.get("卸货位", "")) == str(bay_no):
            slot = str(application.get("取得时段", "") or application.get("期望时段", ""))
            if slot and "-" in slot:
                used_ends.append(slot.split("-")[-1].strip())
    if not used_ends:
        return "09:00-10:00"
    latest = sorted(used_ends)[-1]
    try:
        hour = int(latest.split(":")[0])
    except (ValueError, IndexError):
        hour = 9
    start = f"{hour:02d}:00"
    end = f"{hour + 1:02d}:00"
    return f"{start}-{end}"


def _grant_application(application: dict[str, Any], bay: dict[str, Any], *,
                       time_slot: str | None = None, released_to: str = "") -> dict[str, Any]:
    slot = time_slot or application.get("期望时段") or _next_time_slot(str(bay.get("卸货位编号", "")))
    application["状态"] = APPLICATION_GRANTED
    application["取得时段"] = slot
    application["取得时刻"] = _now()
    application["说明"] = (
        f"{bay.get('车道', '')}（{bay.get('卸货位编号', '')}）已释放给 {application.get('申请班组', '')}，"
        f"取得新时段 {slot}"
    )
    bay["状态"] = BAY_RESERVED
    bay["当前预约"] = None
    bay["当前展位"] = application.get("目标展位", "")
    bay["当前家具"] = application.get("家具类型", "")
    bay["当前家具登记编号"] = ""
    bay["当前班组"] = application.get("申请班组", "")
    bay["当前申请"] = application.get("id")
    bay["当前通行单"] = application.get("通行单号", "")
    bay["预留时段"] = slot
    application["释放给"] = released_to or application.get("申请班组", "")
    return application


def _grant_pending_application(bay_no: str, *, released_to: str = "") -> dict[str, Any] | None:
    application = _latest_application(bay_no, statuses={APPLICATION_WAITING})
    if application is None:
        return None
    bay = _bay(bay_no)
    if bay is None:
        return None
    granted = _grant_application(application, bay, time_slot=application.get("期望时段"),
                                 released_to=released_to or application.get("申请班组", ""))
    _record_event(
        "外道申请取得新时段",
        extra={"bay": bay_no, "lane": bay.get("车道", ""), "group": application.get("申请班组", ""),
               "time_slot": granted.get("取得时段", "")},
    )
    return granted


def withdraw_reservation(reservation_id: int, *, reason: str = "撤回预约") -> dict[str, Any]:
    """撤回预约：只释放确实不再使用的位置；若外道已无人使用则让给等待中的申请。"""
    reservation = store.passage_find("passage_reservation", reservation_id)
    if reservation is None:
        return {"ok": False, "reason": f"预约 {reservation_id} 不存在"}

    ticket = _ticket(int(reservation.get("ticket_id", 0) or 0))
    if str(reservation.get("状态", "")) in {RES_WITHDRAWN, RES_RETURNED}:
        return {
            "ok": True, "idempotent": True,
            "reason": f"预约 {reservation_id} 已撤回",
            "reservation": _reservation_summary(reservation),
            "ticket": ticket,
            "released_bay": None,
            "remaining": [_reservation_summary(r) for r in _reservations(
                ticket_id=int(reservation.get("ticket_id", 0) or 0))],
        }

    now = _now()
    bay_no = str(reservation.get("卸货位", ""))
    reservation["状态"] = RES_WITHDRAWN
    reservation["撤回时刻"] = now
    reservation["撤回原因"] = reason

    bay = _bay(bay_no)
    remaining_on_bay = _active_on_bay(bay_no, exclude_reservation_id=reservation_id)
    released_bay: dict[str, Any] | None = None
    granted: dict[str, Any] | None = None

    if bay is not None and not remaining_on_bay:
        _close_occupancy(bay_no, reason)
        bay["状态"] = BAY_FREE
        bay["当前预约"] = None
        bay["当前展位"] = ""
        bay["当前家具"] = ""
        bay["当前家具登记编号"] = ""
        bay["当前班组"] = ""
        bay["当前申请"] = None
        bay["当前通行单"] = ""
        bay["占用时刻"] = None
        bay["释放时刻"] = now
        bay["释放原因"] = reason
        released_bay = {
            "卸货位": bay_no,
            "车道": bay.get("车道", ""),
            "状态": BAY_FREE,
            "释放原因": reason,
            "释放给": "",
        }
        waiting = _latest_application(bay_no, statuses={APPLICATION_WAITING})
        granted = _grant_pending_application(
            bay_no,
            released_to=waiting.get("申请班组", "") if waiting else "",
        )
        if granted:
            released_bay["释放给"] = granted.get("申请班组", "")
            released_bay["取得时段"] = granted.get("取得时段", "")

    remaining = _reservations(ticket_id=int(reservation.get("ticket_id", 0) or 0))
    if ticket is not None:
        ticket["status"] = TICKET_REDUCED if remaining else TICKET_CLOSED
        ticket["缩减时刻"] = now

    _record_event(
        "撤回占位",
        ticket=ticket,
        extra={
            "reservation": reservation_id,
            "furniture": reservation.get("家具类型", ""),
            "bay": bay_no,
            "lane": reservation.get("车道", ""),
            "released": bool(released_bay),
            "released_to": released_bay.get("释放给", "") if released_bay else "",
        },
    )

    return {
        "ok": True,
        "idempotent": False,
        "reason": f"预约 {reservation_id} 已撤回",
        "reservation": _reservation_summary(reservation),
        "ticket": ticket,
        "released_bay": released_bay,
        "granted_application": granted,
        "remaining": [_reservation_summary(r) for r in remaining],
        # 占位历史仍可查清当时对应哪个展位、哪件家具
        "occupy_history": _format_occupancy(_occupancy_rows(bay_no)[-1])
                          if _occupancy_rows(bay_no) else None,
    }


def release_furniture(furniture_id: int, *, reason: str = "家具配置撤回") -> dict[str, Any]:
    """家具配置撤回时，连带让出该家具仍实际占用的卸货位。"""
    reservations = _reservations(furniture_id=furniture_id)
    withdrawn = [withdraw_reservation(int(r.get("id", 0)), reason=reason) for r in reservations]
    return {
        "ok": True,
        "furniture_id": furniture_id,
        "withdrawn": withdrawn,
        "released_bays": [w.get("released_bay") for w in withdrawn if w.get("released_bay")],
    }


def apply_lane(lane: str, group: str, *, bay_no: str | None = None,
               booth_no: str = "", furniture_type: str = "运输推车", quantity: int = 1,
               time_slot: str | None = None, ticket_no: str = "") -> dict[str, Any]:
    """另一组申请某条车道：占用则冲突并等待原通行单缩减，空闲则取得新时段。"""
    if lane not in LANES:
        return {"ok": False, "reason": f"车道 {lane} 不在允许范围（内道/外道）"}
    bay = _bay_for_lane(lane, bay_no)
    if bay is None:
        return {"ok": False, "reason": f"{lane}没有可用卸货位"}
    bay_id = str(bay.get("卸货位编号", ""))

    occupants = _active_on_bay(bay_id)
    if occupants:
        occupant = occupants[0]
        occupant_ticket = _ticket(int(occupant.get("ticket_id", 0) or 0))
        waiting = _latest_application(bay_id, statuses={APPLICATION_WAITING}, group=group)
        if waiting is None:
            waiting = {
                "id": store.passage_next_id("lane_application"),
                "申请班组": group,
                "车道": lane,
                "卸货位": bay_id,
                "目标展位": booth_no,
                "家具类型": furniture_type,
                "数量": quantity,
                "期望时段": time_slot or "",
                "状态": APPLICATION_WAITING,
                "关联通行单": ticket_no,
                "申请时刻": _now(),
                "取得时段": "",
                "释放给": "",
                "说明": "",
            }
            store.passage_rows("lane_application").append(waiting)
        waiting["说明"] = (
            f"{lane}（{bay_id}）已被 {occupant_ticket.get('申请班组', '') if occupant_ticket else ''}"
            f" 的 {occupant.get('家具类型', '')}（展位 {occupant.get('展位', '')}）占用，"
            f"须等待原通行单 {occupant_ticket.get('通行单号', '') if occupant_ticket else ''} 缩减"
        )
        _record_event("外道申请占用冲突", extra={
            "bay": bay_id, "lane": lane, "group": group,
            "wait_for_ticket": occupant_ticket.get("通行单号", "") if occupant_ticket else "",
        })
        return {
            "ok": False,
            "conflict": True,
            "结果": "等待原通行单缩减",
            "reason": waiting["说明"],
            "车道": lane,
            "卸货位": bay_id,
            "申请": waiting,
            "wait_for_ticket": occupant_ticket.get("通行单号", "") if occupant_ticket else "",
            "占用": {
                "展位": occupant.get("展位", ""),
                "家具类型": occupant.get("家具类型", ""),
                "家具登记编号": occupant.get("家具登记编号", ""),
                "班组": occupant_ticket.get("申请班组", "") if occupant_ticket else "",
                "通行单号": occupant_ticket.get("通行单号", "") if occupant_ticket else "",
            },
        }

    # 卸货位空闲：若已有同组申请处于等待，直接补发新时段
    waiting = _latest_application(bay_id, statuses={APPLICATION_WAITING}, group=group)
    if waiting is not None:
        granted = _grant_application(waiting, bay, time_slot=waiting.get("期望时段") or time_slot,
                                     released_to=group)
        return {
            "ok": True,
            "结果": "取得新时段",
            "reason": granted.get("说明", ""),
            "车道": lane,
            "卸货位": bay_id,
            "申请": granted,
            "取得时段": granted.get("取得时段", ""),
            "释放给": granted.get("释放给", ""),
            "车道说明": lane_release_explanation(lane),
        }

    current = _latest_application(bay_id, statuses={APPLICATION_GRANTED})
    if current is not None and str(current.get("申请班组", "")) == group:
        return {
            "ok": True, "idempotent": True, "结果": "取得新时段",
            "reason": current.get("说明", ""), "车道": lane, "卸货位": bay_id,
            "申请": current, "取得时段": current.get("取得时段", ""),
            "车道说明": lane_release_explanation(lane),
        }
    if current is not None and str(current.get("申请班组", "")) != group:
        return {
            "ok": False, "conflict": True, "结果": "等待原预留释放",
            "reason": f"{lane}（{bay_id}）已预留給 {current.get('申请班组', '')}",
            "车道": lane, "卸货位": bay_id, "占用": {"班组": current.get("申请班组", "")},
            "wait_for_ticket": current.get("关联通行单", ""),
        }

    application = {
        "id": store.passage_next_id("lane_application"),
        "申请班组": group,
        "车道": lane,
        "卸货位": bay_id,
        "目标展位": booth_no,
        "家具类型": furniture_type,
        "数量": quantity,
        "期望时段": time_slot or "",
        "状态": APPLICATION_GRANTED,
        "关联通行单": ticket_no,
        "申请时刻": _now(),
        "取得时段": "",
        "释放给": "",
        "说明": "",
    }
    store.passage_rows("lane_application").append(application)
    granted = _grant_application(application, bay,
                                 time_slot=time_slot or _next_time_slot(bay_id),
                                 released_to=group)
    _record_event("外道申请取得新时段", extra={
        "bay": bay_id, "lane": lane, "group": group, "time_slot": granted.get("取得时段", ""),
    })
    return {
        "ok": True,
        "结果": "取得新时段",
        "reason": granted.get("说明", ""),
        "车道": lane,
        "卸货位": bay_id,
        "申请": granted,
        "取得时段": granted.get("取得时段", ""),
        "释放给": granted.get("释放给", ""),
        "车道说明": lane_release_explanation(lane),
    }


def apply_outer_lane(group: str, **kwargs: Any) -> dict[str, Any]:
    """另一组申请用外道的便捷入口。"""
    return apply_lane(LANE_OUTER, group, **kwargs)


# ---------- 原预约发回 / 缩减 ----------

def pending_transport_items(ticket_id: int) -> list[dict[str, Any]]:
    """当前仍需运输的家具列表。"""
    return [_reservation_summary(r) for r in _reservations(ticket_id=ticket_id)]


def return_original_reservation(ticket_id: int, *, keep_types: tuple[str, ...] = (CABINET_KEYWORD,),
                                reason: str = "退回原预约") -> dict[str, Any]:
    """把原预约发回：只保留继续安装的展柜，其余家具撤回并让出位置。"""
    ticket = _ticket(ticket_id)
    if ticket is None:
        return {"ok": False, "reason": f"通行单 {ticket_id} 不存在"}

    reservations = _reservations(ticket_id=ticket_id)
    if not reservations:
        return {"ok": False, "reason": f"通行单 {ticket.get('通行单号', '')} 当前没有待运输家具",
                "ticket": ticket, "remaining": [], "returned": []}

    returned: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    for reservation in reservations:
        furniture_type = str(reservation.get("家具类型", ""))
        if any(keyword in furniture_type for keyword in keep_types):
            kept.append(reservation)
            continue
        result = withdraw_reservation(int(reservation.get("id", 0)), reason=reason)
        returned.append(result)

    remaining = _reservations(ticket_id=ticket_id)
    ticket["status"] = TICKET_REDUCED
    ticket["缩减时刻"] = _now()
    ticket["剩余运输"] = [r.get("家具类型") for r in remaining]

    _record_event("原预约发回-缩减", ticket=ticket, extra={
        "returned": [r.get("家具类型") for r in returned],
        "remaining": [r.get("家具类型") for r in remaining],
    })

    only_cabinet = all(CABINET_KEYWORD in str(r.get("家具类型", "")) for r in remaining)
    return {
        "ok": True,
        "reason": (
            f"原预约已发回，当前仅 {'、'.join(r.get('家具类型', '') for r in remaining) or '无'}"
            f" 仍需运输"
        ),
        "ticket": ticket,
        "returned": returned,
        "kept": [_reservation_summary(r) for r in kept],
        "remaining": [_reservation_summary(r) for r in remaining],
        "remaining_transport": [_reservation_summary(r) for r in remaining],
        "only_cabinet": only_cabinet,
        "lanes": split_lanes(ticket_id)["lanes"],
        "车道说明": {lane: lane_release_explanation(lane) for lane in LANES},
    }


# ---------- 家具入口 / 搭建进度入口共用视图 ----------

def passage_status(booth_no: str) -> dict[str, Any]:
    """家具配置入口：通行单、车道、占位历史及外道释放去向。"""
    tickets = [t for t in store.passage_rows("passage_ticket")
               if str(t.get("目标展位", "")) == booth_no]
    reservations = _reservations(booth_no=booth_no, active_only=False)
    bays = [b for b in store.passage_rows("loading_bay")
            if any(str(r.get("卸货位", "")) == str(b.get("卸货位编号", "")) for r in reservations)]
    return {
        "ok": True,
        "展位": booth_no,
        "通行单": tickets,
        "预约": [_reservation_summary(r) for r in reservations],
        "待运输": [_reservation_summary(r) for r in reservations if _is_active(r)],
        "only_cabinet": all(CABINET_KEYWORD in str(r.get("家具类型", ""))
                            for r in reservations if _is_active(r)),
        "卸货位占位": [loading_bay_occupancy(str(b.get("卸货位编号", ""))) for b in bays],
        "车道说明": {lane: lane_release_explanation(lane) for lane in LANES},
    }


def construction_gate_plan(node_id: int) -> dict[str, Any]:
    """搭建进度入口：复用通行核验回执安排门口作业。"""
    node = store.find("construction", node_id)
    if node is None:
        return {"ok": False, "reason": f"进度节点 {node_id} 不存在"}

    node_name = str(node.get("节点名称", ""))
    tickets = [t for t in store.passage_rows("passage_ticket")
               if int(t.get("节点编号", t.get("关联节点编号", 0)) or 0) == int(node_id)
               or str(t.get("关联进度节点", "")) == node_name]
    if not tickets:
        return {
            "ok": False,
            "required": False,
            "reason": f"进度节点 {node_name} 未关联通行单，无需通行核验回执",
            "node": node,
        }

    ticket = tickets[-1]
    receipt = _receipt_for_ticket(int(ticket.get("id", 0)))
    if receipt is None:
        return {
            "ok": False,
            "required": True,
            "reason": (
                f"通行单 {ticket.get('通行单号', '')} 尚未完成通行核验，"
                f"进度节点 {node_name} 无法安排门口作业"
            ),
            "node": node,
            "ticket": ticket,
        }

    lane_explanations = {lane: lane_release_explanation(lane) for lane in LANES}
    outer_bay = _bay_for_lane(LANE_OUTER)
    outer_application = _latest_application(
        str(outer_bay.get("卸货位编号", "")),
        statuses={APPLICATION_WAITING, APPLICATION_GRANTED},
    ) if outer_bay else None

    return {
        "ok": True,
        "required": True,
        "node": node,
        "node_id": node_id,
        "ticket": ticket,
        # 同一份回执：家具配置生成，搭建进度直接复用
        "shared_receipt": receipt,
        "receipt": receipt,
        "门口作业": receipt.get("门口作业", []),
        "车道": split_lanes(int(ticket.get("id", 0)))["lanes"],
        "车道说明": lane_explanations,
        "外道申请": outer_application,
        "待运输": pending_transport_items(int(ticket.get("id", 0))),
    }


def validate_construction_gate(node_id: int) -> dict[str, Any]:
    """供搭建进度动作调用：关联了通行单的节点必须已取得核验回执。"""
    plan = construction_gate_plan(node_id)
    if not plan.get("required"):
        return {"ok": True, "required": False, "plan": plan}
    if not plan.get("ok"):
        return {"ok": False, "required": True, "reason": plan.get("reason", ""), "plan": plan}
    return {"ok": True, "required": True, "receipt": plan.get("receipt"), "plan": plan}
