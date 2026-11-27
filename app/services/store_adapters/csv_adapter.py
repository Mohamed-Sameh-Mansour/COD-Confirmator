"""
CSV Bulk Order Importer Adapter.
Allows uploading or pasting CSV files with Arabic or English column headers for rapid testing & batch COD campaigns.
"""
import csv
import io
from typing import Dict, List, Union
from app.core.exceptions import StorePayloadValidationError
from app.core.security import normalize_egyptian_phone
from app.models.order import CartItem, OrderModel, OrderStatus
from app.services.store_adapters.base_adapter import BaseStoreAdapter


class CSVOrderAdapter(BaseStoreAdapter):
    platform_name = "csv_upload"

    def parse_order(self, row: Dict[str, str]) -> OrderModel:
        # Normalize keys (strip BOM and whitespace)
        clean_row = {str(k).strip().lstrip("\ufeff").lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k is not None}

        store_order_id = (
            clean_row.get("store_order_id")
            or clean_row.get("order_id")
            or clean_row.get("id")
            or clean_row.get("رقم الطلب")
        )
        if not store_order_id:
            raise StorePayloadValidationError(f"CSV row missing order ID column: {row}")

        raw_phone = (
            clean_row.get("customer_phone")
            or clean_row.get("phone")
            or clean_row.get("mobile")
            or clean_row.get("رقم الهاتف")
            or clean_row.get("الموبايل")
        )
        if not raw_phone:
            raise StorePayloadValidationError(f"CSV row for order '{store_order_id}' is missing phone number.")

        normalized_phone = normalize_egyptian_phone(str(raw_phone))

        customer_name = (
            clean_row.get("customer_name")
            or clean_row.get("name")
            or clean_row.get("اسم العميل")
            or "عميلنا العزيز"
        )
        shipping_address = (
            clean_row.get("shipping_address")
            or clean_row.get("address")
            or clean_row.get("العنوان")
            or "غير محدد"
        )
        product_name = (
            clean_row.get("product_name")
            or clean_row.get("item_name")
            or clean_row.get("product")
            or clean_row.get("المنتج")
            or "منتج أساسي"
        )
        quantity_str = clean_row.get("quantity") or clean_row.get("qty") or clean_row.get("الكمية") or "1"
        unit_price_str = clean_row.get("unit_price") or clean_row.get("price") or clean_row.get("السعر") or "0"
        total_str = clean_row.get("total_amount") or clean_row.get("total") or clean_row.get("الإجمالي") or ""

        try:
            quantity = max(1, int(float(quantity_str)))
            unit_price = float(unit_price_str)
            total_amount = float(total_str) if total_str else round(quantity * unit_price, 2)
            if unit_price == 0.0 and total_amount > 0:
                unit_price = round(total_amount / quantity, 2)
        except ValueError as exc:
            raise StorePayloadValidationError(f"Invalid numeric values in CSV row for order '{store_order_id}': {exc}") from exc

        cart_item = CartItem(
            product_id=str(clean_row.get("product_id") or f"CSV-{store_order_id}-1"),
            name=str(product_name),
            quantity=quantity,
            unit_price=unit_price,
        )

        return OrderModel(
            store_order_id=str(store_order_id),
            customer_name=str(customer_name),
            customer_phone=normalized_phone,
            shipping_address=str(shipping_address),
            cart_items=[cart_item],
            total_amount=total_amount,
            status=OrderStatus.PENDING_CONTACT,
            platform=self.platform_name,
        )

    def parse_batch(self, csv_content: Union[str, bytes]) -> List[OrderModel]:
        if isinstance(csv_content, bytes):
            text = csv_content.decode("utf-8-sig")
        else:
            text = str(csv_content)

        if not text or not text.strip():
            raise StorePayloadValidationError("Uploaded CSV content is empty.")

        reader = csv.DictReader(io.StringIO(text.strip()))
        orders: List[OrderModel] = []
        for row in reader:
            # Skip completely blank rows
            if not any(v and str(v).strip() for v in row.values()):
                continue
            orders.append(self.parse_order(row))

        if not orders:
            raise StorePayloadValidationError("No valid order rows found in CSV content.")
        return orders
