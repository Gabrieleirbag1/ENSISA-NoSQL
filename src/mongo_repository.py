"""MongoDB repository for the product catalogue.

Products keep references to category and brand documents.  Reads use
``$lookup`` so renaming an entity is immediately visible without rewriting
the whole catalogue.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError

import repository
from models import Brand, CatalogStats, Category, CategoryStats, Product, ProductPage, ProductQuery
from repository import ProductRepository

LOGGER = logging.getLogger(__name__)

PRODUCT_COLLECTION_NAME = "product"
CATEGORY_COLLECTION_NAME = "category"
BRAND_COLLECTION_NAME = "brand"


class MongoProductRepository(ProductRepository):
    """MongoDB implementation of the shared repository contract."""

    def __init__(self, uri: str, db_name: str) -> None:
        self._client = MongoClient(uri)
        self._db = self._client[db_name]
        self._products = self._db[PRODUCT_COLLECTION_NAME]
        self._categories = self._db[CATEGORY_COLLECTION_NAME]
        self._brands = self._db[BRAND_COLLECTION_NAME]

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _entity_id() -> str:
        return uuid.uuid4().hex

    def _get_or_create(self, collection: Any, name: str) -> dict[str, str]:
        existing = collection.find_one({"name": name}, {"_id": 0, "id": 1, "name": 1})
        if existing is not None:
            return existing
        entity = {"id": self._entity_id(), "name": name}
        try:
            collection.insert_one(entity)
        except DuplicateKeyError:
            # A unique name index makes a concurrent insert harmless.
            existing = collection.find_one({"name": name}, {"_id": 0, "id": 1, "name": 1})
            if existing is not None:
                return existing
            raise
        return entity

    def _document_for(self, product: Product) -> dict[str, Any]:
        category = (
            self._get_or_create(self._categories, product.category.name)
            if product.category is not None
            else None
        )
        brand = (
            self._get_or_create(self._brands, product.brand.name)
            if product.brand is not None
            else None
        )
        return {
            "id": product.id or self._entity_id(),
            "name": product.name,
            "description": product.description,
            "category_id": category["id"] if category else None,
            "brand_id": brand["id"] if brand else None,
            "price": product.price,
            "stock": product.stock,
            "rating": product.rating,
            "units_sold": product.units_sold,
            "created_at": product.created_at,
        }

    @staticmethod
    def _product_from_doc(doc: dict[str, Any]) -> Product:
        category = doc.get("category")
        brand = doc.get("brand")
        return Product(
            id=doc["id"],
            name=doc["name"],
            description=doc["description"],
            category=Category(id=category["id"], name=category["name"]) if category else None,
            brand=Brand(id=brand["id"], name=brand["name"]) if brand else None,
            price=doc["price"],
            stock=doc["stock"],
            rating=doc["rating"],
            units_sold=doc["units_sold"],
            created_at=doc["created_at"],
        )

    @staticmethod
    def _lookup_stages() -> list[dict[str, Any]]:
        return [
            {
                "$lookup": {
                    "from": CATEGORY_COLLECTION_NAME,
                    "localField": "category_id",
                    "foreignField": "id",
                    "as": "category",
                }
            },
            {
                "$unwind": {
                    "path": "$category",
                    "preserveNullAndEmptyArrays": True,
                }
            },
            {
                "$lookup": {
                    "from": BRAND_COLLECTION_NAME,
                    "localField": "brand_id",
                    "foreignField": "id",
                    "as": "brand",
                }
            },
            {"$unwind": {"path": "$brand", "preserveNullAndEmptyArrays": True}},
        ]

    def create_product(self, product: Product) -> Product:
        document = self._document_for(product)
        self._products.insert_one(document)
        stored = self.get_product(document["id"])
        assert stored is not None
        return stored

    def create_products(self, products: list[Product]) -> list[Product]:
        if not products:
            return []
        documents = [self._document_for(product) for product in products]
        self._products.insert_many(documents, ordered=True)
        result = list(
            self._products.aggregate(
                self._lookup_stages()
                + [{"$match": {"id": {"$in": [doc["id"] for doc in documents]}}}]
            )
        )
        by_id = {doc["id"]: self._product_from_doc(doc) for doc in result}
        return [by_id[doc["id"]] for doc in documents]

    def get_product(self, product_id: str) -> Product | None:
        if not product_id:
            return None
        pipeline = [{"$match": {"id": product_id}}] + self._lookup_stages()
        doc = next(iter(self._products.aggregate(pipeline)), None)
        return self._product_from_doc(doc) if doc is not None else None

    def update_product(self, product: Product) -> Product:
        existing = self._products.find_one({"id": product.id}, {"created_at": 1})
        if existing is None:
            raise repository.EntityNotFoundError(f"product id {product.id!r} not found")
        document = self._document_for(product)
        document["id"] = product.id
        document["created_at"] = existing["created_at"]
        self._products.replace_one({"id": product.id}, document)
        updated = self.get_product(product.id)
        assert updated is not None
        return updated

    def _pipeline_for(
        self, query: ProductQuery, *, include_page: bool = True
    ) -> list[dict[str, Any]]:
        match: dict[str, Any] = {}
        if query.price_min is not None or query.price_max is not None:
            match["price"] = {}
            if query.price_min is not None:
                match["price"]["$gte"] = query.price_min
            if query.price_max is not None:
                match["price"]["$lte"] = query.price_max
        if query.min_rating is not None:
            match["rating"] = {"$gte": query.min_rating}
        if query.in_stock is not None:
            match["stock"] = {"$gt": 0} if query.in_stock else 0
        if query.search_text is not None:
            pattern = re.escape(query.search_text)
            match["$or"] = [
                {"name": {"$regex": pattern, "$options": "i"}},
                {"description": {"$regex": pattern, "$options": "i"}},
            ]

        stages: list[dict[str, Any]] = [{"$match": match}] + self._lookup_stages()
        entity_match: dict[str, Any] = {}
        if query.category is not None:
            entity_match["category.name"] = query.category
        if query.brand is not None:
            entity_match["brand.name"] = query.brand
        if entity_match:
            stages.append({"$match": entity_match})
        direction = ASCENDING if query.sort_ascending else DESCENDING
        stages.append({"$sort": {query.sort_field: direction, "id": ASCENDING}})
        if include_page:
            page_size = max(1, min(100, query.page_size))
            page = max(1, query.page)
            stages.extend(
                [
                    {"$skip": (page - 1) * page_size},
                    {"$limit": page_size},
                ]
            )
        return stages

    def list_products(self, query: ProductQuery) -> ProductPage:
        page_size = max(1, min(100, query.page_size))
        page = max(1, query.page)
        base = self._pipeline_for(query, include_page=False)
        pipeline = [
            {
                "$facet": {
                    "items": base + [{"$skip": (page - 1) * page_size}, {"$limit": page_size}],
                    "count": base + [{"$count": "value"}],
                }
            }
        ]
        result = next(iter(self._products.aggregate(pipeline)), {"items": [], "count": []})
        items = [self._product_from_doc(doc) for doc in result["items"]]
        total = result["count"][0]["value"] if result["count"] else 0
        total_pages = (total + page_size - 1) // page_size if total else 0
        return ProductPage(items, total, page, page_size, total_pages)

    def explain_list_products(self, query: ProductQuery) -> dict[str, Any]:
        """Return MongoDB's execution plan for a catalogue query."""
        return self._products.database.command(
            "explain",
            {
                "aggregate": PRODUCT_COLLECTION_NAME,
                "pipeline": self._pipeline_for(query),
                "cursor": {},
            },
        )

    def delete_product(self, product_id: str) -> None:
        result = self._products.delete_one({"id": product_id})
        if result.deleted_count == 0:
            raise repository.EntityNotFoundError(f"product id {product_id!r} not found")

    def get_stats(self) -> CatalogStats:
        summary = next(
            iter(
                self._products.aggregate(
                    [
                        {
                            "$group": {
                                "_id": None,
                                "total": {"$sum": 1},
                                "average": {"$avg": "$price"},
                            }
                        }
                    ]
                )
            ),
            None,
        )
        if summary is None:
            return CatalogStats(0, 0.0, {})
        groups = self._products.aggregate(
            self._lookup_stages()
            + [
                {"$match": {"category": {"$ne": None}}},
                {
                    "$group": {
                        "_id": "$category.name",
                        "count": {"$sum": 1},
                        "average": {"$avg": "$price"},
                        "total_value": {"$sum": {"$multiply": ["$price", "$stock"]}},
                    }
                },
                {"$sort": {"_id": ASCENDING}},
            ]
        )
        by_category = {
            doc["_id"]: CategoryStats(doc["count"], doc["average"], doc["total_value"])
            for doc in groups
        }
        return CatalogStats(summary["total"], summary["average"], by_category)

    def ensure_indexes(self) -> None:
        self._products.create_index([("id", ASCENDING)], unique=True, name="product_id")
        self._products.create_index(
            [
                ("category_id", ASCENDING),
                ("price", ASCENDING),
                ("created_at", DESCENDING),
                ("id", ASCENDING),
            ],
            name="category_price_created",
        )
        self._products.create_index(
            [
                ("brand_id", ASCENDING),
                ("price", ASCENDING),
                ("created_at", DESCENDING),
                ("id", ASCENDING),
            ],
            name="brand_price_created",
        )
        self._products.create_index(
            [
                ("rating", ASCENDING),
                ("stock", ASCENDING),
                ("created_at", DESCENDING),
                ("id", ASCENDING),
            ],
            name="rating_stock_created",
        )
        self._products.create_index(
            [("created_at", DESCENDING), ("id", ASCENDING)], name="created_id"
        )
        self._categories.create_index([("id", ASCENDING)], unique=True, name="category_id")
        self._categories.create_index([("name", ASCENDING)], unique=True, name="category_name")
        self._brands.create_index([("id", ASCENDING)], unique=True, name="brand_id")
        self._brands.create_index([("name", ASCENDING)], unique=True, name="brand_name")

    def list_categories(self) -> list[Category]:
        return [
            Category(id=doc["id"], name=doc["name"])
            for doc in self._categories.find({}, {"_id": 0}).sort("name", ASCENDING)
        ]

    def get_category(self, category_id: str) -> Category | None:
        doc = self._categories.find_one({"id": category_id}, {"_id": 0})
        return Category(id=doc["id"], name=doc["name"]) if doc else None

    def rename_category(self, category_id: str, new_name: str) -> Category:
        entity = self.get_category(category_id)
        if entity is None:
            raise repository.EntityNotFoundError(f"category id {category_id!r} not found")
        name = new_name.strip()
        if entity.name != name:
            self._categories.update_one({"id": category_id}, {"$set": {"name": name}})
        return Category(category_id, name)

    def delete_category(self, category_id: str) -> int:
        if self.get_category(category_id) is None:
            raise repository.EntityNotFoundError(f"category id {category_id!r} not found")
        affected = self._products.update_many(
            {"category_id": category_id}, {"$set": {"category_id": None}}
        ).modified_count
        self._categories.delete_one({"id": category_id})
        return affected

    def list_brands(self) -> list[Brand]:
        return [
            Brand(id=doc["id"], name=doc["name"])
            for doc in self._brands.find({}, {"_id": 0}).sort("name", ASCENDING)
        ]

    def get_brand(self, brand_id: str) -> Brand | None:
        doc = self._brands.find_one({"id": brand_id}, {"_id": 0})
        return Brand(id=doc["id"], name=doc["name"]) if doc else None

    def rename_brand(self, brand_id: str, new_name: str) -> Brand:
        entity = self.get_brand(brand_id)
        if entity is None:
            raise repository.EntityNotFoundError(f"brand id {brand_id!r} not found")
        name = new_name.strip()
        if entity.name != name:
            self._brands.update_one({"id": brand_id}, {"$set": {"name": name}})
        return Brand(brand_id, name)

    def delete_brand(self, brand_id: str) -> int:
        if self.get_brand(brand_id) is None:
            raise repository.EntityNotFoundError(f"brand id {brand_id!r} not found")
        affected = self._products.update_many(
            {"brand_id": brand_id}, {"$set": {"brand_id": None}}
        ).modified_count
        self._brands.delete_one({"id": brand_id})
        return affected
