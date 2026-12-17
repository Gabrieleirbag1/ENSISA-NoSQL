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
from pymongo import ASCENDING, DESCENDING, HASHED, MongoClient, ReturnDocument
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


def _parse_object_id(raw_id: str) -> ObjectId | None:
    if isinstance(raw_id, str) and ObjectId.is_valid(raw_id):
        return ObjectId(raw_id)
    return None


def _build_entity(entity_name: str | None, entity_class: type[Category] | type[Brand]):
    if entity_name is None:
        return None
    return entity_class(id=entity_name, name=entity_name)


def _get_entity_name(entity: Category | Brand | None) -> str | None:
    return entity.name if entity is not None else None


def _document_to_product(product_document: dict[str, Any]) -> Product:
    return Product(
        id=str(product_document["_id"]),
        name=product_document["name"],
        description=product_document["description"],
        category=_build_entity(product_document["category"], Category),
        brand=_build_entity(product_document["brand"], Brand),
        price=product_document["price"],
        stock=product_document["stock"],
        rating=product_document["rating"],
        units_sold=product_document["units_sold"],
        created_at=product_document["created_at"],
    )


def _product_to_document(product: Product) -> dict[str, Any]:
    return {
        "_id": ObjectId(),
        "name": product.name,
        "description": product.description,
        "category": _get_entity_name(product.category),
        "brand": _get_entity_name(product.brand),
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
        self._mongo_client = MongoClient(uri, serverMonitoringMode="poll")
        self._database = self._mongo_client[db_name]
        self._product_collection: Collection = self._database[PRODUCT_COLLECTION_NAME]

    def _find_entity(self, entity_field: str, entity_id: str, entity_class):
        if not entity_id:
            return None
        if self._product_collection.count_documents({entity_field: entity_id}, limit=1) == 0:
            return None
        return entity_class(id=entity_id, name=entity_id)

    def _list_entities(self, entity_field: str, entity_class):
        sorted_names = sorted(
            entity_name
            for entity_name in self._product_collection.distinct(entity_field)
            if entity_name is not None
        )
        return [entity_class(id=entity_name, name=entity_name) for entity_name in sorted_names]

    def _rename_entity(self, entity_field: str, entity_id: str, new_name: str, entity_class):
        trimmed_name = new_name.strip()
        if self._find_entity(entity_field, entity_id, entity_class) is None:
            raise EntityNotFoundError(f"{entity_field} id {entity_id!r} not found")
        if entity_id != trimmed_name:
            self._product_collection.update_many(
                {entity_field: entity_id}, {"$set": {entity_field: trimmed_name or None}}
            )
        return entity_class(id=trimmed_name, name=trimmed_name)

    def _detach_entity(self, entity_field: str, entity_id: str) -> int:
        if not entity_id:
            raise EntityNotFoundError(f"{entity_field} id {entity_id!r} not found")
        update_result = self._product_collection.update_many(
            {entity_field: entity_id}, {"$set": {entity_field: None}}
        )
        if update_result.matched_count == 0:
            raise EntityNotFoundError(f"{entity_field} id {entity_id!r} not found")
        return update_result.matched_count

    def close(self) -> None:
        """Release backend resources. Called once at shutdown."""
        LOGGER.info("close()")
        # raise NotImplementedError("TODO: implement 'close' using MongoDB")
        self._mongo_client.close()

    def create_product(self, product: Product) -> Product:
        """Create a single product.

        The repository generates the product ``id`` (the placeholder carried
        on ``product`` is replaced); a referenced category / brand is
        auto-created on first sight of its name. Returns the stored product.
        """
        LOGGER.info("create_product(%r, %s, %d)", product.name, product.price, product.stock)
        # raise NotImplementedError("TODO: implement 'create_product' using MongoDB")
        product_document = _product_to_document(product)
        self._product_collection.insert_one(product_document)
        return _document_to_product(product_document)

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
        product_documents = [_product_to_document(product) for product in products]
        self._product_collection.insert_many(product_documents, ordered=True)
        return [_document_to_product(product_document) for product_document in product_documents]

    def get_product(self, product_id: str) -> Product | None:
        """Return the product with ``product_id`` (entities materialized at fetch time).

        Never raises: an unknown or malformed id yields ``None``.
        """
        LOGGER.info("get_product(%r)", product_id)
        # raise NotImplementedError("TODO: implement 'get_product' using MongoDB")
        object_id = _parse_object_id(product_id)
        if object_id is None:
            return None
        product_document = self._product_collection.find_one({"_id": object_id})
        return _document_to_product(product_document) if product_document is not None else None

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
        object_id = _parse_object_id(product.id)
        updated_document = None
        if object_id is not None:
            updated_document = self._product_collection.find_one_and_update(
                {"_id": object_id},
                {
                    "$set": {
                        "name": product.name,
                        "description": product.description,
                        "category": _get_entity_name(product.category),
                        "brand": _get_entity_name(product.brand),
                        "price": product.price,
                        "stock": product.stock,
                        "rating": product.rating,
                        "units_sold": product.units_sold,
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
        if updated_document is None:
            raise EntityNotFoundError(f"product id {product.id!r} not found")
        return _document_to_product(updated_document)

    def list_products(self, query: ProductQuery) -> ProductPage:
        """Filter, sort and paginate products according to ``query``.

        ``price_min`` / ``price_max`` are inclusive; the ``category`` /
        ``brand`` filters are by NAME (exact, case-sensitive);
        ``search_text`` is a case-insensitive substring match on the product
        name or description. Ties on ``sort_field`` are broken by ``id`` ascending.
        """
        LOGGER.info("list_products(%r)", query)
        # raise NotImplementedError("TODO: implement 'list_products' using MongoDB")
        mongo_filter: dict[str, Any] = {}
        if query.category is not None:
            mongo_filter["category"] = query.category
        if query.brand is not None:
            mongo_filter["brand"] = query.brand
        price_range: dict[str, float] = {}
        if query.price_min is not None:
            price_range["$gte"] = query.price_min
        if query.price_max is not None:
            price_range["$lte"] = query.price_max
        if price_range:
            mongo_filter["price"] = price_range
        if query.min_rating is not None:
            mongo_filter["rating"] = {"$gte": query.min_rating}
        if query.in_stock is not None:
            mongo_filter["stock"] = {"$gt": 0} if query.in_stock else 0
        if query.search_text is not None:
            search_regex = {"$regex": re.escape(query.search_text), "$options": "i"}
            mongo_filter["$or"] = [{"name": search_regex}, {"description": search_regex}]

        # An unanchored case-insensitive regex cannot use index bounds: without
        # a hint the planner walks the whole sort index and fetches every
        # document in index order, which is slower than a collection scan.
        index_hint = {"$natural": 1} if query.search_text is not None else None
        if mongo_filter:
            hint_option = {"hint": index_hint} if index_hint else {}
            matching_count = self._product_collection.count_documents(mongo_filter, **hint_option)
        else:
            matching_count = self._product_collection.estimated_document_count()

        page_size = max(1, min(100, query.page_size))
        page_number = max(1, query.page)
        total_pages = (matching_count + page_size - 1) // page_size if matching_count else 0
        sort_direction = ASCENDING if query.sort_ascending else DESCENDING
        product_cursor = (
            self._product_collection.find(mongo_filter)
            .sort([(query.sort_field, sort_direction), ("_id", ASCENDING)])
            .skip((page_number - 1) * page_size)
            .limit(page_size)
        )
        if index_hint:
            product_cursor = product_cursor.hint(index_hint)
        page_products = [
            _document_to_product(product_document) for product_document in product_cursor
        ]
        return ProductPage(
            items=page_products,
            total=matching_count,
            page=page_number,
            page_size=page_size,
            total_pages=total_pages,
        )

    def delete_product(self, product_id: str) -> None:
        """Delete the product with ``product_id``; returns ``None``.

        An unknown or malformed id raises ``repository.EntityNotFoundError``.
        """
        LOGGER.info("delete_product(%r)", product_id)
        # raise NotImplementedError("TODO: implement 'delete_product' using MongoDB")
        object_id = _parse_object_id(product_id)
        if object_id is None:
            raise EntityNotFoundError(f"product id {product_id!r} not found")
        delete_result = self._product_collection.delete_one({"_id": object_id})
        if delete_result.deleted_count == 0:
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
        facet_result = next(
            self._product_collection.aggregate(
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
        if not facet_result["overall"]:
            return CatalogStats(total=0, average_price=0.0, by_category={})
        overall_stats = facet_result["overall"][0]
        return CatalogStats(
            total=overall_stats["total"],
            average_price=float(overall_stats["average_price"]),
            by_category={
                category_group["_id"]: CategoryStats(
                    count=category_group["count"],
                    average_price=float(category_group["average_price"]),
                    total_value=float(category_group["total_value"]),
                )
                for category_group in facet_result["by_category"]
            },
        )

    def configure(self) -> None:
        """Shard the product collection on a hashed ``_id``. Idempotent.

        No-op when the server is not a ``mongos`` router (standalone mongod).
        """
        LOGGER.info("configure()")
        if self._mongo_client.admin.command("hello").get("msg") != "isdbgrid":
            return
        self._product_collection.create_index([("_id", HASHED)])
        self._mongo_client.admin.command(
            "shardCollection", self._product_collection.full_name, key={"_id": HASHED}
        )

    def ensure_indexes(self) -> None:
        """Ensure backend indexes exist. Idempotent."""
        LOGGER.info("ensure_indexes()")
        # Not required immediately. Can be implemented later.
        self._product_collection.create_index([("created_at", DESCENDING), ("_id", ASCENDING)])
        self._product_collection.create_index([("price", ASCENDING), ("_id", ASCENDING)])
        for entity_field in ("category", "brand"):
            self._product_collection.create_index(
                [(entity_field, ASCENDING), ("created_at", DESCENDING), ("_id", ASCENDING)]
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
        return self._find_entity("category", category_id, Category)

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
        return self._detach_entity("category", category_id)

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
        return self._find_entity("brand", brand_id, Brand)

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
        return self._detach_entity("brand", brand_id)
