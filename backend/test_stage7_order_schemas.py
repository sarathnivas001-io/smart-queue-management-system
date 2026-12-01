"""
Stage 7.1: Order Schemas and Input Validation Test Suite

Verifies:
1. Valid order request.
2. Empty items list rejected.
3. Zero quantity rejected.
4. Negative quantity rejected.
5. Invalid menu item ID rejected.
6. Duplicate menu item IDs rejected.
7. Excessively long notes rejected.
8. Empty notes normalized to None.
9. Multiple valid order items accepted.
10. Client-supplied price or total fields are not accepted as trusted input.
11. Order response schema correctly validates ORM-style data.
12. Existing OrderStatus values are accepted.

Pure schema and validation tests; does not modify or access production database.
"""

from datetime import datetime, timezone
from decimal import Decimal
import pydantic
from pydantic import ValidationError

from app.models.enums import OrderStatus
from app.schemas.order import (
    OrderCreate,
    OrderItemCreate,
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
)


def run_stage7_order_schemas_tests():
    print("=" * 70)
    print("STAGE 7.1: ORDER SCHEMAS & INPUT VALIDATION TEST SUITE")
    print("=" * 70)

    # --------------------------------------------------------------------------
    # Test 1: Valid order request
    # --------------------------------------------------------------------------
    order_in = OrderCreate(
        items=[
            OrderItemCreate(menu_item_id=1, quantity=2, confirmed_unit_price=Decimal("1.00"), notes="Extra spicy"),
        ],
        special_instructions="Deliver to table 4",
    )
    assert len(order_in.items) == 1
    assert order_in.items[0].menu_item_id == 1
    assert order_in.items[0].quantity == 2
    assert order_in.items[0].confirmed_unit_price == Decimal("1.00")
    assert order_in.items[0].notes == "Extra spicy"
    assert order_in.special_instructions == "Deliver to table 4"
    print("[PASS] Test 1: Valid order request accepted.")

    try:
        OrderItemCreate(menu_item_id=1, quantity=1)
        assert False, "Missing customer-confirmed price should have raised ValidationError"
    except ValidationError as exc:
        assert "confirmed_unit_price" in str(exc)
    print("[PASS] Test 1a: Missing customer-confirmed price is rejected.")

    # --------------------------------------------------------------------------
    # Test 2: Empty items list rejected
    # --------------------------------------------------------------------------
    try:
        OrderCreate(items=[])
        assert False, "Empty items list should have raised ValidationError"
    except ValidationError as exc:
        err_str = str(exc)
        assert "items" in err_str
    print("[PASS] Test 2: Empty items list rejected.")

    # --------------------------------------------------------------------------
    # Test 3: Zero quantity rejected
    # --------------------------------------------------------------------------
    try:
        OrderItemCreate(menu_item_id=1, quantity=0, confirmed_unit_price=Decimal("1.00"))
        assert False, "Zero quantity should have raised ValidationError"
    except ValidationError as exc:
        assert "quantity" in str(exc)
    print("[PASS] Test 3: Zero quantity rejected.")

    # --------------------------------------------------------------------------
    # Test 4: Negative quantity rejected
    # --------------------------------------------------------------------------
    try:
        OrderItemCreate(menu_item_id=1, quantity=-5, confirmed_unit_price=Decimal("1.00"))
        assert False, "Negative quantity should have raised ValidationError"
    except ValidationError as exc:
        assert "quantity" in str(exc)
    print("[PASS] Test 4: Negative quantity rejected.")

    # --------------------------------------------------------------------------
    # Test 5: Invalid menu item ID rejected (zero or negative)
    # --------------------------------------------------------------------------
    try:
        OrderItemCreate(menu_item_id=0, quantity=1, confirmed_unit_price=Decimal("1.00"))
        assert False, "Zero menu_item_id should have raised ValidationError"
    except ValidationError as exc:
        assert "menu_item_id" in str(exc)

    try:
        OrderItemCreate(menu_item_id=-10, quantity=1, confirmed_unit_price=Decimal("1.00"))
        assert False, "Negative menu_item_id should have raised ValidationError"
    except ValidationError as exc:
        assert "menu_item_id" in str(exc)
    print("[PASS] Test 5: Invalid menu item ID rejected.")

    # --------------------------------------------------------------------------
    # Test 6: Duplicate menu item IDs rejected
    # --------------------------------------------------------------------------
    try:
        OrderCreate(
            items=[
                OrderItemCreate(menu_item_id=42, quantity=1, confirmed_unit_price=Decimal("1.00"), notes="Item 1"),
                OrderItemCreate(menu_item_id=42, quantity=2, confirmed_unit_price=Decimal("1.00"), notes="Duplicate item 1"),
            ]
        )
        assert False, "Duplicate menu_item_id should have raised ValidationError"
    except ValidationError as exc:
        assert "Duplicate menu_item_id" in str(exc)
    print("[PASS] Test 6: Duplicate menu item IDs rejected.")

    # --------------------------------------------------------------------------
    # Test 7: Excessively long notes rejected
    # --------------------------------------------------------------------------
    too_long = "x" * 256
    try:
        OrderItemCreate(menu_item_id=1, quantity=1, confirmed_unit_price=Decimal("1.00"), notes=too_long)
        assert False, "Excessively long notes should have raised ValidationError"
    except ValidationError as exc:
        assert "notes" in str(exc)

    try:
        OrderCreate(
            items=[OrderItemCreate(menu_item_id=1, quantity=1, confirmed_unit_price=Decimal("1.00"))],
            special_instructions=too_long,
        )
        assert False, "Excessively long special_instructions should have raised ValidationError"
    except ValidationError as exc:
        assert "special_instructions" in str(exc)
    print("[PASS] Test 7: Excessively long notes rejected.")

    # --------------------------------------------------------------------------
    # Test 8: Empty notes normalized to None
    # --------------------------------------------------------------------------
    item_empty = OrderItemCreate(menu_item_id=1, quantity=1, confirmed_unit_price=Decimal("1.00"), notes="")
    assert item_empty.notes is None, f"Expected None, got {item_empty.notes!r}"

    item_spaces = OrderItemCreate(menu_item_id=1, quantity=1, confirmed_unit_price=Decimal("1.00"), notes="    ")
    assert item_spaces.notes is None, f"Expected None, got {item_spaces.notes!r}"

    order_spaces = OrderCreate(
        items=[item_empty],
        special_instructions="   \t  \n  ",
    )
    assert order_spaces.special_instructions is None, f"Expected None, got {order_spaces.special_instructions!r}"
    print("[PASS] Test 8: Empty notes normalized to None.")

    # --------------------------------------------------------------------------
    # Test 9: Multiple valid order items accepted
    # --------------------------------------------------------------------------
    multi_order = OrderCreate(
        items=[
            OrderItemCreate(menu_item_id=1, quantity=1, confirmed_unit_price=Decimal("1.00"), notes="No onions"),
            OrderItemCreate(menu_item_id=2, quantity=3, confirmed_unit_price=Decimal("1.00")),
            OrderItemCreate(menu_item_id=3, quantity=5, confirmed_unit_price=Decimal("1.00"), notes="Gluten free"),
        ]
    )
    assert len(multi_order.items) == 3
    assert multi_order.items[0].menu_item_id == 1
    assert multi_order.items[1].menu_item_id == 2
    assert multi_order.items[2].menu_item_id == 3
    print("[PASS] Test 9: Multiple valid order items accepted.")

    # --------------------------------------------------------------------------
    # Test 10: Client-supplied price or total fields are not accepted as trusted input
    # --------------------------------------------------------------------------
    # Untrusted fields on OrderItemCreate
    untrusted_item_inputs = [
        {"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00", "unit_price": 5.0},
        {"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00", "price": 5.0},
        {"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00", "subtotal": 10.0},
        {"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00", "item_name_snapshot": "Fake Burger"},
    ]
    for untrusted in untrusted_item_inputs:
        try:
            OrderItemCreate.model_validate(untrusted)
            assert False, f"Untrusted input {untrusted} should have been rejected"
        except ValidationError:
            pass

    # Untrusted fields on OrderCreate
    untrusted_order_inputs = [
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "total_amount": 100.0},
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "status": "COMPLETED"},
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "user_id": 99},
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "session_id": 10},
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "counter_id": 2},
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "token_number": 7},
        {"items": [{"menu_item_id": 1, "quantity": 1, "confirmed_unit_price": "1.00"}], "order_number": "ORD-MALICIOUS"},
    ]
    for untrusted in untrusted_order_inputs:
        try:
            OrderCreate.model_validate(untrusted)
            assert False, f"Untrusted input {untrusted} should have been rejected"
        except ValidationError:
            pass
    print("[PASS] Test 10: Client-supplied price, status, or total fields strictly rejected via extra='forbid'.")

    # --------------------------------------------------------------------------
    # Test 11: Order response schema correctly validates ORM-style data
    # --------------------------------------------------------------------------
    now = datetime.now(timezone.utc)

    class MockOrderItemORM:
        def __init__(self, item_id, menu_id, name, price, qty, subtotal, notes=None):
            self.id = item_id
            self.order_id = 500
            self.menu_item_id = menu_id
            self.item_name_snapshot = name
            self.unit_price = Decimal(str(price))
            self.quantity = qty
            self.subtotal = Decimal(str(subtotal))
            self.notes = notes
            self.created_at = now
            self.updated_at = now

    class MockOrderORM:
        def __init__(self):
            self.id = 500
            self.user_id = 15
            self.order_number = "ORD-20261118-0500"
            self.session_id = 3
            self.token_number = 42
            self.status = OrderStatus.PENDING
            self.total_amount = Decimal("37.50")
            self.special_instructions = "Handle with care"
            self.placed_at = now
            self.ready_at = None
            self.completed_at = None
            self.cancelled_at = None
            self.cancellation_reason = None
            self.created_at = now
            self.updated_at = now
            self.items = [
                MockOrderItemORM(1, 10, "Double Cheeseburger", "15.00", 2, "30.00", "No pickles"),
                MockOrderItemORM(2, 11, "Iced Latte", "7.50", 1, "7.50"),
            ]

    orm_data = MockOrderORM()
    order_resp = OrderResponse.model_validate(orm_data)

    assert order_resp.id == 500
    assert order_resp.order_number == "ORD-20261118-0500"
    assert order_resp.session_id == 3
    assert order_resp.token_number == 42
    assert order_resp.status == OrderStatus.PENDING
    assert order_resp.total_amount == Decimal("37.50")
    assert order_resp.special_instructions == "Handle with care"
    assert len(order_resp.items) == 2
    assert order_resp.items[0].item_name_snapshot == "Double Cheeseburger"
    assert order_resp.items[0].subtotal == Decimal("30.00")
    assert order_resp.items[0].notes == "No pickles"
    assert order_resp.items[1].item_name_snapshot == "Iced Latte"
    assert order_resp.items[1].notes is None
    assert order_resp.created_at == now
    assert order_resp.items[0].unit_price == Decimal("15.00")
    assert order_resp.items[0].subtotal == Decimal("30.00")
    assert order_resp.is_replayed is False

    # Also verify PaginatedResponse / OrderListResponse
    paginated = OrderListResponse.create(items=[order_resp], total=1, page=1, size=20)
    assert paginated.total == 1
    assert len(paginated.items) == 1
    assert paginated.pages == 1
    assert paginated.items[0].id == 500
    print("[PASS] Test 11: Order response and paginated response correctly validate ORM-style data.")

    # --------------------------------------------------------------------------
    # Test 12: Replay metadata is preserved by the public response schema
    # --------------------------------------------------------------------------
    orm_data.is_replayed = True
    replay_resp = OrderResponse.model_validate(orm_data)
    assert replay_resp.is_replayed is True
    print("[PASS] Test 12: Order replay metadata is included in OrderResponse.")

    # --------------------------------------------------------------------------
    # Test 13: Existing OrderStatus values are accepted
    # --------------------------------------------------------------------------
    valid_statuses = [
        OrderStatus.PENDING,
        OrderStatus.PLACED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY_FOR_PICKUP,
        OrderStatus.COMPLETED,
        OrderStatus.CANCELLED,
    ]
    for st in valid_statuses:
        orm_data.status = st
        resp = OrderResponse.model_validate(orm_data)
        assert resp.status == st

    # Invalid status string rejected
    orm_data.status = "NON_EXISTENT_STATUS"
    try:
        OrderResponse.model_validate(orm_data)
        assert False, "Invalid OrderStatus should have raised ValidationError"
    except ValidationError:
        pass
    print("[PASS] Test 13: Existing OrderStatus values accepted; invalid status rejected.")

    print("\n" + "=" * 70)
    print("ALL 13 STAGE 7.1 ORDER SCHEMA & VALIDATION TESTS PASSED WITH ZERO FAILURES!")
    print("=" * 70)


if __name__ == "__main__":
    run_stage7_order_schemas_tests()
