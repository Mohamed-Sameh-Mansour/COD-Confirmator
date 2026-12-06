"""
Abstract Base Store Adapter for Multi-Platform Order Ingestion.
"""
from abc import ABC, abstractmethod
from typing import Any, List
from app.models.order import OrderModel


class BaseStoreAdapter(ABC):
    """Base interface that all store adapters (Shopify, WooCommerce, Custom JSON, CSV) implement."""

    platform_name: str = "base"

    @abstractmethod
    def parse_order(self, payload: Any) -> OrderModel:
        """Parses a single order payload into a normalized OrderModel."""
        raise NotImplementedError

    def parse_batch(self, payload: Any) -> List[OrderModel]:
        """Parses one or more orders into a list of normalized OrderModels."""
        return [self.parse_order(payload)]
