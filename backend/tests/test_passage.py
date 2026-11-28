"""家具配置通行核验回归测试。

覆盖需求里的现场场景：
1. 登记 / 确认共用数量 + 占用位置展位关系统一校验，设计审核门禁与确认口径不变；
2. 同一展示柜不可占两个卸货位；
3. 占位可查清当时对应哪个展位、哪件家具；
4. 门口确认进门后拆两条独立车道（展柜内道、桌子外道），两个班组轮流进入；
5. 撤桌与另一组申请外道发生占用冲突，撤桌后外道释放给该组并取得新时段；
6. 搭建进度办理展柜继续安装复用同一份通行核验回执；
7. 原预约发回后仅展柜仍需运输，两个入口都解释外道释放给了谁。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import passage, service_for
from app.store import store


class PassageTestBase(unittest.TestCase):
    """每个用例重置内部表，保证场景独立。"""

    def setUp(self):
        store.__init__()

    def _furniture_service(self):
        return service_for("furniture")

    def _enter(self):
        result = passage.confirm_entry(1, operator="门口值班")
        self.assertTrue(result["ok"], result.get("reason"))
        return result

    def _withdraw_table(self):
        return passage.withdraw_reservation(1, reason="撤桌")


class TestFurnitureUnifiedValidation(PassageTestBase):
    """登记与确认对数量、占用位置展位关系的处理已收拢到同一校验。"""

    def test_quantity_rules_unchanged(self):
        svc = self._furniture_service()
        self.assertEqual(svc.validate_entry({"数量需求": "abc", "备注说明": "BOOT-A01"}),
                         ["数量需求格式不正确"])
        self.assertEqual(svc.validate_entry({"数量需求": "0", "备注说明": "BOOT-A01"}),
                         ["数量需求必须大于0"])

    def test_booth_relation_shared_by_register_and_confirm(self):
        svc = self._furniture_service()
        row = {"数量需求": "2", "备注说明": "BOOT-ZZ99"}
        self.assertIn("展位 BOOT-ZZ99 不存在", svc.validate_entry(row)[0])
        # 确认动作复用同一份校验，而不是另起一套展位判断。
        found = store.find("furniture", 3)
        original = found["备注说明"]
        found["备注说明"] = "BOOT-ZZ99"
        allowed, reason = svc.validate_action(3, "确认配置")
        found["备注说明"] = original
        self.assertFalse(allowed)
        self.assertIn("BOOT-ZZ99", reason)

    def test_design_gate_unchanged_on_confirm(self):
        svc = self._furniture_service()
        self.assertEqual(svc.validate_action(4, "确认配置"), (True, ""))
        design = store.find("design", 1)
        design["status"] = "待确认"
        allowed, reason = svc.validate_action(4, "确认配置")
        design["status"] = "已确认"
        self.assertFalse(allowed)
        self.assertIn("设计方案尚未审核", reason)


class TestCabinetSingleBay(PassageTestBase):
    """同一展示柜不可占两个卸货位。"""

    def test_cabinet_cannot_hold_two_bays(self):
        self._enter()
        reservation = store.passage_find("passage_reservation", 2)
        duplicate = dict(reservation)
        duplicate.update({"id": 99, "车道": "外道", "卸货位": "卸货位-2"})
        store.passage_rows("passage_reservation").append(duplicate)
        conflicts = passage.split_lanes(1)["conflicts"]
        self.assertTrue(any("同一展示柜不可占两个卸货位" in c for c in conflicts),
                        conflicts)


class TestOccupancyTraceability(PassageTestBase):
    """占位能查清当时对应哪个展位、哪件家具。"""

    def test_occupancy_records_booth_and_furniture(self):
        self._enter()
        for bay, furniture, booth in (
            ("卸货位-1", "展示柜", "BOOT-A01"),
            ("卸货位-2", "展示桌", "BOOT-A01"),
        ):
            view = passage.loading_bay_occupancy(bay)
            self.assertTrue(view["占用"])
            self.assertEqual(view["当前占位"]["展位"], booth)
            self.assertEqual(view["当前占位"]["家具类型"], furniture)
            self.assertEqual(view["当前占位"]["班组"], "A01安装组")

    def test_withdrawal_keeps_history_and_releases_bay(self):
        self._enter()
        result = self._withdraw_table()
        self.assertTrue(result["ok"])
        self.assertEqual(result["released_bay"]["卸货位"], "卸货位-2")
        history = passage.loading_bay_occupancy("卸货位-2")["历史占位"][-1]
        self.assertEqual(history["展位"], "BOOT-A01")
        self.assertEqual(history["家具类型"], "展示桌")
        self.assertEqual(history["释放原因"], "撤桌")
        self.assertTrue(history["释放时刻"])

    def test_withdraw_does_not_release_inner_lane_still_in_use(self):
        """撤回外道桌子不影响内道仍在继续安装的展柜。"""
        self._enter()
        self._withdraw_table()
        inner = passage.lane_release_explanation("内道")
        self.assertEqual(inner["状态"], "占用中")
        self.assertEqual(inner["家具类型"], "展示柜")


class TestTwoLanesAtGate(PassageTestBase):
    """现场确认进门后分成两道独立车道。"""

    def test_entry_splits_inner_and_outer(self):
        result = self._enter()
        lanes = result["lanes"]
        self.assertEqual([r["家具类型"] for r in lanes["内道"]["预约"]], ["展示柜"])
        self.assertEqual([r["家具类型"] for r in lanes["外道"]["预约"]], ["展示桌"])
        self.assertEqual(lanes["内道"]["卸货位"], "卸货位-1")
        self.assertEqual(lanes["外道"]["卸货位"], "卸货位-2")

    def test_receipt_contains_gate_operations_for_both_lanes(self):
        result = self._enter()
        operations = result["receipt"]["门口作业"]
        lanes = {op["车道"] for op in operations}
        self.assertEqual(lanes, {"内道", "外道"})
        self.assertEqual(result["receipt"]["回执单号"], "RCPT-0001")

    def test_entry_is_idempotent(self):
        self._enter()
        second = passage.confirm_entry(1)
        self.assertTrue(second["ok"])
        self.assertTrue(second.get("idempotent"))


class TestOuterLaneConflict(PassageTestBase):
    """撤桌与另一组申请外道发生占用冲突。"""

    def test_apply_outer_while_table_holds_it_waits(self):
        self._enter()
        result = passage.apply_outer_lane("B02安装组", booth_no="BOOT-A02",
                                          time_slot="11:00-12:00")
        self.assertFalse(result["ok"])
        self.assertEqual(result["结果"], "等待原通行单缩减")
        self.assertEqual(result["wait_for_ticket"], "PASS-A01-001")
        self.assertIn("展示桌", result["reason"])

    def test_withdraw_table_grants_new_slot_to_applicant(self):
        self._enter()
        passage.apply_outer_lane("B02安装组", booth_no="BOOT-A02",
                                 time_slot="11:00-12:00")
        withdrawn = self._withdraw_table()
        granted = withdrawn["granted_application"]
        self.assertEqual(granted["状态"], "已取得新时段")
        self.assertEqual(granted["申请班组"], "B02安装组")
        self.assertEqual(withdrawn["released_bay"]["释放给"], "B02安装组")
        self.assertEqual(passage.lane_release_explanation("外道")["释放给"], "B02安装组")

    def test_apply_outer_when_free_gets_new_slot(self):
        self._enter()
        self._withdraw_table()
        result = passage.apply_outer_lane("C03安装组", booth_no="BOOT-B01")
        self.assertTrue(result["ok"])
        self.assertEqual(result["结果"], "取得新时段")
        self.assertTrue(result["取得时段"])


class TestConstructionSharedReceipt(PassageTestBase):
    """搭建进度共用通行核验回执安排门口作业。"""

    def test_advance_blocked_without_receipt(self):
        svc = service_for("construction")
        allowed, reason = svc.validate_action(3, "更新进度")
        self.assertFalse(allowed)
        self.assertIn("尚未完成通行核验", reason)

    def test_advance_uses_same_receipt(self):
        self._enter()
        # 搭建进度办理展柜继续安装的同时，另一组申请进外道。
        passage.apply_outer_lane("B02安装组", booth_no="BOOT-A02", time_slot="11:00-12:00")
        self._withdraw_table()
        svc = service_for("construction")
        allowed, _ = svc.validate_action(3, "更新进度")
        self.assertTrue(allowed)
        entry, message = svc.run_action(3, "更新进度")
        self.assertIsNotNone(entry)
        plan = passage.construction_gate_plan(3)
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["shared_receipt"]["回执单号"], "RCPT-0001")
        self.assertEqual(plan["车道说明"]["外道"]["释放给"], "B02安装组")
        events = [e for e in store.event_log.for_module("construction", 3)
                  if e["action"] == "门口作业安排"]
        self.assertTrue(events)

    def test_unrelated_node_needs_no_receipt(self):
        svc = service_for("construction")
        allowed, _ = svc.validate_action(1, "更新进度")
        self.assertTrue(allowed)


class TestReturnOriginalReservation(PassageTestBase):
    """把原预约发回：当前仅展柜仍需运输，两个入口都解释外道去向。"""

    def test_only_cabinet_remains_after_return(self):
        self._enter()
        result = passage.return_original_reservation(1)
        self.assertTrue(result["ok"])
        self.assertTrue(result["only_cabinet"])
        types = [r["家具类型"] for r in result["remaining"]]
        self.assertEqual(types, ["展示柜"])
        self.assertIn("仅 展示柜 仍需运输", result["reason"])

    def test_furniture_entry_and_construction_entry_agree_on_outer_lane(self):
        self._enter()
        passage.apply_outer_lane("B02安装组", booth_no="BOOT-A02",
                                 time_slot="11:00-12:00")
        returned = passage.return_original_reservation(1)

        furniture_view = passage.passage_status("BOOT-A01")
        gate_plan = passage.construction_gate_plan(3)

        for view in (furniture_view["车道说明"], returned["车道说明"],
                     gate_plan["车道说明"]):
            outer = view["外道"]
            self.assertEqual(outer["释放给"], "B02安装组")
            self.assertIn("B02安装组", outer["说明"])
        self.assertTrue(furniture_view["only_cabinet"])

    def test_return_twice_is_safe(self):
        self._enter()
        passage.return_original_reservation(1)
        second = passage.return_original_reservation(1)
        self.assertTrue(second["ok"])
        self.assertTrue(second["only_cabinet"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
