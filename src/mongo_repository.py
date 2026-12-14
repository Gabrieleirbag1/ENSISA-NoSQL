"""=== TO COMPLETE ===

This file is the implementation gap: 15 of the 17 methods are stubs
(``ensure_indexes`` is a deliberate no-op, ``create_products`` is provided).

The ``InMemoryProductRepository`` in ``memory_repository.py`` is the reference
behavior. Implement this repository on MongoDB.

No application-level caching, no Python tricks: speed must come from the
database.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
from pymongo.collection import Collection

from models import (
    Brand,
    CatalogStats,
    Category,
    CategoryStats,
    Product,
    ProductPage,
    ProductQuery,
)
from repository import EntityNotFoundError, ProductRepository

LOGGER = logging.getLogger(__name__)

# The Mongo collection that holds products. A neutral contract detail: the
# test fixtures and seeder import this to know where to clean up. Deliberately
# NOT a performance hint (no mention of indexes, $text, keyset, projections).
PRODUCT_COLLECTION_NAME = "product"


def _object_id(value: str) -> ObjectId | None:
    if isinstance(value, str) and ObjectId.is_valid(value):
        return ObjectId(value)
    return None


def _entity_ref(name: str | None, factory: type[Category] | type[Brand]):
    if name is None:
        return None
    return factory(id=name, name=name)


def _entity_name(entity: Category | Brand | None) -> str | None:
    return entity.name if entity is not None else None


def _to_product(doc: dict[str, Any]) -> Product:
    return Product(
        id=str(doc["_id"]),
        name=doc["name"],
        description=doc["description"],
        category=_entity_ref(doc["category"], Category),
        brand=_entity_ref(doc["brand"], Brand),
        price=doc["price"],
        stock=doc["stock"],
        rating=doc["rating"],
        units_sold=doc["units_sold"],
        created_at=doc["created_at"],
    )


def _to_document(product: Product) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "name": product.name,
        "description": product.description,
        "category": _entity_name(product.category),
        "brand": _entity_name(product.brand),
        "price": product.price,
        "stock": product.stock,
        "rating": product.rating,
        "units_sold": product.units_sold,
        "created_at": product.created_at,
    }


class MongoProductRepository(ProductRepository):
    """MongoDB-backed repository. The 17 methods below are the same contract as
    ``InMemoryProductRepository``, implemented on MongoDB.

    ``__init__`` receives the URI and DB name from the factory; it does NOT
    read environment variables. 15 of the 17 methods currently raise
    ``NotImplementedError`` (``ensure_indexes`` is a deliberate no-op,
    ``create_products`` is provided).

    The member docstrings state the contract ONLY. They deliberately contain
    NO hints about indexes, ``$text``, keyset pagination, or projections.

    Name matching follows the same convention: every name comparison is
    case-sensitive (``Books`` and ``books`` are two distinct entities); the
    only case-insensitive match is ``ProductQuery.search_text``.
    """

    def __init__(self, uri: str, db_name: str) -> None:
        self._uri = uri
        self._db_name = db_name
        # Lazy client: no connection is opened until an operation actually runs.
        self._client = MongoClient(uri, serverMonitoringMode="poll")
        self._db = self._client[db_name]
        self._products: Collection = self._db[PRODUCT_COLLECTION_NAME]

    def _get_entity(self, field: str, entity_id: str, factory):
        if not entity_id:
            return None
        if self._products.count_documents({field: entity_id}, limit=1) == 0:
            return None
        return factory(id=entity_id, name=entity_id)

    def _list_entities(self, field: str, factory):
        names = sorted(name for name in self._products.distinct(field) if name is not None)
        return [factory(id=name, name=name) for name in names]

    def _rename_entity(self, field: str, entity_id: str, new_name: str, factory):
        trimmed = new_name.strip()
        if self._get_entity(field, entity_id, factory) is None:
            raise EntityNotFoundError(f"{field} id {entity_id!r} not found")
        if entity_id != trimmed:
            self._products.update_many({field: entity_id}, {"$set": {field: trimmed or None}})
        return factory(id=trimmed, name=trimmed)

    def _delete_entity(self, field: str, entity_id: str) -> int:
        if not entity_id:
            raise EntityNotFoundError(f"{field} id {entity_id!r} not found")
        result = self._products.update_many({field: entity_id}, {"$set": {field: None}})
        if result.matched_count == 0:
            raise EntityNotFoundError(f"{field} id {entity_id!r} not found")
        return result.matched_count

    def close(self) -> None:
        """Release backend resources. Called once at shutdown."""
        LOGGER.info("close()")
        # raise NotImplementedError("TODO: implement 'close' using MongoDB")
        self._client.close()

    def create_product(self, product: Product) -> Product:
        """Create a single product.

        The repository generates the product ``id`` (the placeholder carried
        on ``product`` is replaced); a referenced category / brand is
        auto-created on first sight of its name. Returns the stored product.
        """
        LOGGER.info("create_product(%r, %s, %d)", product.name, product.price, product.stock)
        # raise NotImplementedError("TODO: implement 'create_product' using MongoDB")
        doc = _to_document(product)
        self._products.insert_one(doc)
        return _to_product(doc)

    def create_products(self, products: list[Product]) -> list[Product]:
        """Insert many products in one bulk call (the seed path).

        Each product ``id`` is generated by the repository, as in
        ``create_product``. The referenced entities are created ONCE per name
        for the whole batch. Returns the stored products in input order; an
        empty input returns an empty list.
        """
        LOGGER.info("create_products(%d)", len(products))
        # Not required immediately. Can be implemented later.
        if not products:
            return []
        docs = [_to_document(p) for p in products]
        self._products.insert_many(docs, ordered=True)
        return [_to_product(doc) for doc in docs]

    def get_product(self, product_id: str) -> Product | None:
        """Return the product with ``product_id`` (entities materialized at fetch time).

        Never raises: an unknown or malformed id yields ``None``.
        """
        LOGGER.info("get_product(%r)", product_id)
        # raise NotImplementedError("TODO: implement 'get_product' using MongoDB")
        oid = _object_id(product_id)
        if oid is None:
            return None
        doc = self._products.find_one({"_id": oid})
        return _to_product(doc) if doc is not None else None

    def update_product(self, product: Product) -> Product:
        """Fully replace the mutable fields of the stored product targeted by ``product.id``.

        An unknown or malformed ``product.id`` raises
        ``repository.EntityNotFoundError``. The argument ``created_at`` is
        IGNORED: the stored value is kept. ``category`` / ``brand`` are
        re-bound BY NAME: the argument entity ids are ignored, an unknown name
        is auto-created, and ``None`` detaches the product from that entity.
        The repository does NOT re-validate the fields: it trusts the typed
        product. Returns the updated product.
        """
        LOGGER.info("update_product(%r, %r)", product.id, product.name)
        # raise NotImplementedError("TODO: implement 'update_product' using MongoDB")
        oid = _object_id(product.id)
        updated = None
        if oid is not None:
            updated = self._products.find_one_and_update(
                {"_id": oid},
                {
                    "$set": {
                        "name": product.name,
                        "description": product.description,
                        "category": _entity_name(product.category),
                        "brand": _entity_name(product.brand),
                        "price": product.price,
                        "stock": product.stock,
                        "rating": product.rating,
                        "units_sold": product.units_sold,
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
        if updated is None:
            raise EntityNotFoundError(f"product id {product.id!r} not found")
        return _to_product(updated)

    def list_products(self, query: ProductQuery) -> ProductPage:
        """Filter, sort and paginate products according to ``query``.

        ``price_min`` / ``price_max`` are inclusive; the ``category`` /
        ``brand`` filters are by NAME (exact, case-sensitive);
        ``search_text`` is a case-insensitive substring match on the product
        name or description. Ties on ``sort_field`` are broken by ``id`` ascending.
        """
        LOGGER.info("list_products(%r)", query)
        # raise NotImplementedError("TODO: implement 'list_products' using MongoDB")
        criteria: dict[str, Any] = {}
        if query.category is not None:
            criteria["category"] = query.category
        if query.brand is not None:
            criteria["brand"] = query.brand
        price: dict[str, float] = {}
        if query.price_min is not None:
            price["$gte"] = query.price_min
        if query.price_max is not None:
            price["$lte"] = query.price_max
        if price:
            criteria["price"] = price
        if query.min_rating is not None:
            criteria["rating"] = {"$gte": query.min_rating}
        if query.in_stock is not None:
            criteria["stock"] = {"$gt": 0} if query.in_stock else 0
        if query.search_text is not None:
            pattern = {"$regex": re.escape(query.search_text), "$options": "i"}
            criteria["$or"] = [{"name": pattern}, {"description": pattern}]

        # An unanchored case-insensitive regex cannot use index bounds: without
        # a hint the planner walks the whole sort index and fetches every
        # document in index order, which is slower than a collection scan.
        hint = {"$natural": 1} if query.search_text is not None else None
        if criteria:
            total = self._products.count_documents(criteria, **({"hint": hint} if hint else {}))
        else:
            total = self._products.estimated_document_count()

        page_size = max(1, min(100, query.page_size))
        page = max(1, query.page)
        total_pages = (total + page_size - 1) // page_size if total else 0
        direction = ASCENDING if query.sort_ascending else DESCENDING
        cursor = (
            self._products.find(criteria)
            .sort([(query.sort_field, direction), ("_id", ASCENDING)])
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        if hint:
            cursor = cursor.hint(hint)
        items = [_to_product(doc) for doc in cursor]
        return ProductPage(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def delete_product(self, product_id: str) -> None:
        """Delete the product with ``product_id``; returns ``None``.

        An unknown or malformed id raises ``repository.EntityNotFoundError``.
        """
        LOGGER.info("delete_product(%r)", product_id)
        # raise NotImplementedError("TODO: implement 'delete_product' using MongoDB")
        oid = _object_id(product_id)
        if oid is None or self._products.delete_one({"_id": oid}).deleted_count == 0:
            raise EntityNotFoundError(f"product id {product_id!r} not found")

    def get_stats(self) -> CatalogStats:
        """Return whole-catalog statistics.

        ``total`` is the number of products in the catalog: a plain count of
        stored products, not a total price, not a total stock, and not a
        count of distinct product names. ``by_category`` contains ONLY
        products that HAVE a category, keyed by the current category name and
        sorted by codepoint order; uncategorized products are excluded from
        ``by_category`` (they still count in ``total`` / ``average_price``).
        """
        LOGGER.info("get_stats()")
        # raise NotImplementedError("TODO: implement 'get_stats' using MongoDB")
        result = next(
            self._products.aggregate(
                [
                    {
                        "$facet": {
                            "overall": [
                                {
                                    "$group": {
                                        "_id": None,
                                        "total": {"$sum": 1},
                                        "average_price": {"$avg": "$price"},
                                    }
                                }
                            ],
                            "by_category": [
                                {"$match": {"category": {"$ne": None}}},
                                {
                                    "$group": {
                                        "_id": "$category",
                                        "count": {"$sum": 1},
                                        "average_price": {"$avg": "$price"},
                                        "total_value": {
                                            "$sum": {"$multiply": ["$price", "$stock"]}
                                        },
                                    }
                                },
                                {"$sort": {"_id": 1}},
                            ],
                        }
                    }
                ]
            )
        )
        if not result["overall"]:
            return CatalogStats(total=0, average_price=0.0, by_category={})
        overall = result["overall"][0]
        return CatalogStats(
            total=overall["total"],
            average_price=float(overall["average_price"]),
            by_category={
                group["_id"]: CategoryStats(
                    count=group["count"],
                    average_price=float(group["average_price"]),
                    total_value=float(group["total_value"]),
                )
                for group in result["by_category"]
            },
        )

    def ensure_indexes(self) -> None:
        """Ensure backend indexes exist. Idempotent."""
        LOGGER.info("ensure_indexes()")
        # Not required immediately. Can be implemented later.
        self._products.create_index([("created_at", DESCENDING), ("_id", ASCENDING)])
        self._products.create_index([("price", ASCENDING), ("_id", ASCENDING)])
        for field in ("category", "brand"):
            self._products.create_index(
                [(field, ASCENDING), ("created_at", DESCENDING), ("_id", ASCENDING)]
            )

    def list_categories(self) -> list[Category]:
        """Return every category, sorted by name ascending (codepoint order).

        Categories are created implicitly when products are saved with an
        unknown name.
        """
        LOGGER.info("list_categories()")
        # raise NotImplementedError("TODO: implement 'list_categories' using MongoDB")
        return self._list_entities("category", Category)

    def get_category(self, category_id: str) -> Category | None:
        """Return the category with ``category_id`` or ``None``.

        Never raises. Whether the id must denote an existing category is
        implementation-defined: this backend yields ``None`` for an unknown
        or malformed id, ``""`` included. Categories are created implicitly when
        products are saved with an unknown name.
        """
        LOGGER.info("get_category(%r)", category_id)
        # raise NotImplementedError("TODO: implement 'get_category' using MongoDB")
        return self._get_entity("category", category_id, Category)

    def rename_category(self, category_id: str, new_name: str) -> Category:
        """Rename the category; ``new_name`` is trimmed.

        An unknown or malformed ``category_id`` raises
        ``repository.EntityNotFoundError``; a name identical to the current
        one (case-sensitive) is a no-op returning the entity. Whether the
        ``id`` is preserved across a rename is implementation-defined (see
        the ``Category.id`` / ``Brand.id`` docstrings); every product
        referencing the category carries the new name at the next fetch.
        Returns the renamed entity.
        """
        LOGGER.info("rename_category(%r, %r)", category_id, new_name)
        # raise NotImplementedError("TODO: implement 'rename_category' using MongoDB")
        return self._rename_entity("category", category_id, new_name, Category)

    def delete_category(self, category_id: str) -> int:
        """Delete the category; returns the number of products affected.

        Every product that carried the category is detached (its ``category``
        becomes ``None``; the product survives, nothing is deleted on the
        product side). A category only exists while a product carries its name,
        so an unknown id, ``""`` or a name no product carries raises
        ``repository.EntityNotFoundError``.
        """
        LOGGER.info("delete_category(%r)", category_id)
        # raise NotImplementedError("TODO: implement 'delete_category' using MongoDB")
        return self._delete_entity("category", category_id)

    def list_brands(self) -> list[Brand]:
        """Return every brand, sorted by name ascending (codepoint order).

        Brands are created implicitly when products are saved with an unknown
        name.
        """
        LOGGER.info("list_brands()")
        # raise NotImplementedError("TODO: implement 'list_brands' using MongoDB")
        return self._list_entities("brand", Brand)

    def get_brand(self, brand_id: str) -> Brand | None:
        """Return the brand with ``brand_id`` or ``None``.

        Never raises. Whether the id must denote an existing brand is
        implementation-defined: this backend yields ``None`` for an unknown
        or malformed id, ``""`` included. Brands are created implicitly when
        products are saved with an unknown name.
        """
        LOGGER.info("get_brand(%r)", brand_id)
        # raise NotImplementedError("TODO: implement 'get_brand' using MongoDB")
        return self._get_entity("brand", brand_id, Brand)

    def rename_brand(self, brand_id: str, new_name: str) -> Brand:
        """Rename the brand; ``new_name`` is trimmed.

        An unknown or malformed ``brand_id`` raises
        ``repository.EntityNotFoundError``; a name identical to the current
        one (case-sensitive) is a no-op returning the entity. Whether the
        ``id`` is preserved across a rename is implementation-defined (see
        the ``Category.id`` / ``Brand.id`` docstrings); every product
        referencing the brand carries the new name at the next fetch. Returns
        the renamed entity.
        """
        LOGGER.info("rename_brand(%r, %r)", brand_id, new_name)
        # raise NotImplementedError("TODO: implement 'rename_brand' using MongoDB")
        return self._rename_entity("brand", brand_id, new_name, Brand)

    def delete_brand(self, brand_id: str) -> int:
        """Delete the brand; returns the number of products affected.

        Every product that carried the brand is detached (its ``brand``
        becomes ``None``; the product survives, nothing is deleted on the
        product side). A brand only exists while a product carries its name,
        so an unknown id, ``""`` or a name no product carries raises
        ``repository.EntityNotFoundError``.
        """
        LOGGER.info("delete_brand(%r)", brand_id)
        # raise NotImplementedError("TODO: implement 'delete_brand' using MongoDB")
        return self._delete_entity("brand", brand_id)
