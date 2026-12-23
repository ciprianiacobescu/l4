"""The comparison of two contract files (L4-CTR-002, contract-drift D3)."""

import copy
import json
from typing import Any

import pytest
import yaml

from l4.contracts.compare import ContractError, compare_bytes, compare_openapi, parse_openapi

BASE = """
openapi: 3.0.3
info: {title: Orders, version: "1"}
paths:
  /orders:
    post:
      operationId: createOrder
      summary: Create an order
      tags: [orders]
      requestBody:
        content:
          application/json:
            schema: {$ref: "#/components/schemas/Order"}
      responses:
        200:
          description: created
          content:
            application/json:
              schema: {$ref: "#/components/schemas/Order"}
  /orders/{id}/:
    parameters:
      - {name: id, in: path, required: true, schema: {type: string}}
    get:
      parameters:
        - {name: expand, in: query, schema: {type: string, enum: [a, b]}}
      responses:
        "404": {description: none}
components:
  schemas:
    Order:
      type: object
      required: [sku, note]
      properties:
        sku: {type: string, description: the article, example: A-1}
        note: {type: string}
"""


def doc(text: str = BASE) -> dict[str, Any]:
    return parse_openapi(text.encode(), "source")


def changed(edit) -> dict[str, Any]:
    out = copy.deepcopy(yaml.safe_load(BASE))
    edit(out)
    return parse_openapi(yaml.safe_dump(out, sort_keys=False).encode(), "source")


def order(document: dict) -> dict:
    return document["components"]["schemas"]["Order"]


def diffs(source: dict, mine: dict | None = None) -> list:
    return compare_openapi(source, doc() if mine is None else mine)


def pointers(difference) -> dict[str, str]:
    return dict(difference.pointers)


def test_equal_documents_have_no_difference_and_yaml_and_json_agree() -> None:
    as_json = parse_openapi(json.dumps(yaml.safe_load(BASE), default=str).encode(), "copy")
    assert diffs(doc()) == [] and diffs(doc(), as_json) == []


def test_scn_ctr_03_a_new_operation_in_the_source() -> None:
    source = changed(lambda d: d["paths"].update({"/orders/{id}/cancel": {"post": {"responses": {}}}}))
    [found] = diffs(source)
    assert (found.kind, found.method, found.path) == ("missing_in_copy", "POST", "/orders/{id}/cancel")
    [back] = diffs(doc(), source)
    assert (back.kind, back.method, back.path) == ("only_in_copy", "POST", "/orders/{id}/cancel")


def test_scn_ctr_04_a_changed_request() -> None:
    def edit(d):
        order(d)["properties"]["coupon"] = {"type": "string"}
        order(d)["required"] = ["sku"]

    [found] = diffs(changed(edit))
    assert (found.kind, found.method, found.path) == ("differs", "POST", "/orders")
    base = "/requestBody/content/application~1json/schema"
    assert pointers(found)[f"{base}/properties/coupon"] == "only in source"
    assert pointers(found)[f"{base}/required"] == "value"


def test_scn_ctr_05_wording_is_no_difference() -> None:
    def edit(d):
        post = d["paths"]["/orders"]["post"]
        post.update(operationId="newOrder", summary="Other", description="Long", tags=["shop"])
        post["externalDocs"] = {"url": "https://docs.example.invalid"}
        post["x-internal"] = True
        post["responses"][200]["description"] = "other words"
        order(d)["title"] = "An order"
        order(d)["properties"]["sku"].update(description="other", example="B-2", examples=["C-3"])
        schemas = d["components"]["schemas"]
        schemas["PurchaseOrder"] = schemas.pop("Order")
        text = json.dumps(d["paths"], default=str).replace("schemas/Order", "schemas/PurchaseOrder")
        d["paths"] = json.loads(text)
        d["paths"]["/orders/"] = d["paths"].pop("/orders")
        d["paths"]["/orders/{id}"] = d["paths"].pop("/orders/{id}/")
        order_list = d["components"]["schemas"]["PurchaseOrder"]
        order_list["required"] = ["note", "sku"]

    assert diffs(changed(edit)) == []


@pytest.mark.parametrize("name", ["description", "title", "example", "tags", "x-trace", "summary", "operationId"])
def test_scn_ctr_06_a_property_named_like_a_keyword_counts(name: str) -> None:
    source = changed(lambda d: order(d)["properties"].update({name: {"type": "string"}}))
    found = diffs(source)
    assert [d.kind for d in found] == ["differs"]
    assert f"/requestBody/content/application~1json/schema/properties/{name}" in pointers(found[0])


@pytest.mark.parametrize("name", ["properties", "schemas", "responses", "content", "default", "enum", "required"])
def test_a_property_named_like_a_container_is_still_a_schema(name: str) -> None:
    def add(words):
        return changed(lambda d: order(d)["properties"].update({name: {"type": "string", "description": words}}))

    assert compare_openapi(add("one"), add("two")) == []


def test_names_under_other_name_maps_are_data() -> None:
    def edit(d):
        post = d["paths"]["/orders"]["post"]
        post["responses"][200]["headers"] = {"x-total": {"schema": {"type": "integer"}}}
        post["security"] = [{"x-api-key": []}]

    [found] = diffs(changed(edit))
    assert pointers(found) == {"/responses/200/headers": "only in source", "/security": "only in source"}


def test_a_security_scheme_name_is_data() -> None:
    def scheme(name):
        return changed(lambda d: d["paths"]["/orders"]["post"].update(security=[{name: []}]))

    [found] = compare_openapi(scheme("x-api-key"), scheme("x-other-key"))
    assert found.path == "/orders"
    assert compare_openapi(scheme("title"), scheme("summary"))


def test_values_of_default_and_enum_are_data() -> None:
    def with_default(value):
        return changed(lambda d: order(d)["properties"]["note"].update(default=value))

    assert compare_openapi(with_default({"title": "a"}), with_default({"title": "b"}))
    assert compare_openapi(with_default(1), with_default(True))


def test_parameters_are_matched_by_place_and_name() -> None:
    def moved(d):
        item = d["paths"]["/orders/{id}/"]
        item["get"]["parameters"] = [item.pop("parameters")[0], *item["get"]["parameters"]]

    assert diffs(changed(moved)) == []

    def own_wins(d):
        d["paths"]["/orders/{id}/"]["get"]["parameters"].append(
            {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}
        )

    [found] = diffs(changed(own_wins))
    assert pointers(found) == {"/parameters/path:id/schema/type": "value"}


def test_a_referenced_parameter_is_resolved() -> None:
    def edit(d):
        item = d["paths"]["/orders/{id}/"]
        d["components"]["parameters"] = {"Id": item["parameters"][0]}
        item["parameters"] = [{"$ref": "#/components/parameters/Id"}]

    assert diffs(changed(edit)) == []


def test_order_matters_only_outside_sets() -> None:
    def enum(values):
        return changed(lambda d: order(d)["properties"]["note"].update(enum=values))

    def one_of(values):
        return changed(lambda d: order(d)["properties"].update(note={"oneOf": values}))

    assert compare_openapi(enum(["a", "b"]), enum(["b", "a"])) == []
    assert compare_openapi(
        one_of([{"type": "string"}, {"type": "integer"}]), one_of([{"type": "integer"}, {"type": "string"}])
    )


def test_the_documents_security_counts_unless_the_operation_has_its_own() -> None:
    secured = changed(lambda d: d.update(security=[{"token": []}]))
    assert [pointers(d) for d in diffs(secured)] == [{"/security": "only in source"}, {"/security": "only in source"}]

    def public(d):
        d["security"] = [{"token": []}]
        d["paths"]["/orders"]["post"]["security"] = []

    assert [d.path for d in diffs(changed(public), secured)] == ["/orders"]


def test_a_recursive_schema_ends_and_may_be_renamed() -> None:
    def recursive(name, kind="string"):
        def edit(d):
            d["components"]["schemas"][name] = {
                "type": "object",
                "properties": {"next": {"$ref": f"#/components/schemas/{name}"}, "v": {"type": kind}},
            }
            order(d)["properties"]["note"] = {"$ref": f"#/components/schemas/{name}"}

        return changed(edit)

    assert compare_openapi(recursive("Node"), recursive("Link")) == []
    [found] = compare_openapi(recursive("Node"), recursive("Link", "integer"))
    assert any(p.endswith("/note/properties/v/type") for p in pointers(found))


def test_interlinked_recursive_schemas_stay_cheap() -> None:
    def linked(last):
        def edit(d):
            names = [f"S{i}" for i in range(14)]
            for name in names:
                d["components"]["schemas"][name] = {
                    "properties": {other: {"$ref": f"#/components/schemas/{other}"} for other in names}
                }
            d["components"]["schemas"]["S13"]["properties"]["v"] = {"type": last}
            order(d)["properties"]["note"] = {"$ref": "#/components/schemas/S0"}

        return changed(edit)

    assert compare_openapi(linked("string"), linked("string")) == []
    assert len(compare_openapi(linked("string"), linked("integer"))) == 1
    added = changed(lambda d: d["paths"].update({"/x": {"get": {"responses": {}}}}))
    assert len(compare_openapi(added, linked("string"))) == 2


def test_two_schemas_that_point_at_each_other_with_keywords_beside_the_ref() -> None:
    def looped(kind):
        def edit(d):
            schemas = d["components"]["schemas"]
            schemas["A"] = {"$ref": "#/components/schemas/B", "nullable": True}
            schemas["B"] = {"$ref": "#/components/schemas/A", "format": kind}
            order(d)["properties"]["note"] = {"$ref": "#/components/schemas/A"}

        return changed(edit)

    assert compare_openapi(looped("a"), looped("a")) == []
    assert compare_openapi(looped("a"), looped("b"))
    added = changed(lambda d: d["paths"].update({"/x": {"get": {"responses": {}}}}))
    assert compare_openapi(added, looped("a"))


def test_keywords_beside_a_ref_are_compared_at_every_place() -> None:
    wrapper = {"$ref": "#/components/schemas/Y"}

    def shaped(document, at_a, at_b):
        schemas = document["components"]["schemas"]
        schemas["Y"] = {"type": "string"}
        order(document)["properties"].update(a=at_a, b=at_b)

    def shared(d):
        d["components"]["schemas"]["W"] = {**wrapper, "readOnly": True}
        shaped(d, {"$ref": "#/components/schemas/W"}, {"$ref": "#/components/schemas/W"})

    def inlined(d):
        shaped(d, {**wrapper, "readOnly": True}, {**wrapper, "writeOnly": True})

    found = compare_openapi(changed(shared), changed(inlined))
    base = "/requestBody/content/application~1json/schema/properties/b"
    assert f"{base}/writeOnly" in pointers(found[0]) and f"{base}/readOnly" in pointers(found[0])


def test_a_shared_path_item_keeps_its_operations_beside_other_keys() -> None:
    def shared(kind):
        def edit(d):
            d["components"]["pathItems"] = {"P": {"get": {"parameters": [{"name": "q", "in": kind}]}}}
            d["paths"]["/p"] = {"$ref": "#/components/pathItems/P", "parameters": []}

        return changed(edit)

    [found] = compare_openapi(shared("query"), shared("header"))
    assert (found.method, found.path) == ("GET", "/p")


def test_a_path_item_that_cannot_be_followed_is_compared_as_text() -> None:
    def remote(target):
        return changed(lambda d: d["paths"].update({"/p": {"$ref": target}}))

    assert compare_openapi(remote("./a.yaml"), remote("./a.yaml")) == []
    [found] = compare_openapi(remote("./a.yaml"), remote("./b.yaml"))
    assert (found.kind, found.path) == ("differs", "/p")
    [missing] = diffs(remote("./a.yaml"))
    assert (missing.kind, missing.path) == ("missing_in_copy", "/p")


@pytest.mark.parametrize("ref", ["#/components/schemas/Gone", "https://schemas.example.invalid/a.json"])
def test_a_dangling_or_remote_ref_is_compared_as_text(ref: str) -> None:
    def pointing(target):
        return changed(lambda d: order(d)["properties"].update(note={"$ref": target}))

    assert compare_openapi(pointing(ref), pointing(ref)) == []
    assert compare_openapi(pointing(ref), pointing(ref + "x"))


def test_the_digest_follows_the_difference_and_not_the_wording() -> None:
    def typed(kind, words="w"):
        def edit(d):
            order(d)["properties"]["note"] = {"type": kind, "description": words}

        return changed(edit)

    [first] = diffs(typed("integer"))
    [reworded] = diffs(typed("integer", "other"))
    [other] = diffs(typed("boolean"))
    assert first.digest == reworded.digest
    assert first.pointers == other.pointers and first.digest != other.digest

    def added(kind):
        return changed(lambda d: d["paths"].update({"/x": {"get": {"parameters": [{"name": "q", "in": kind}]}}}))

    assert diffs(added("query"))[0].digest != diffs(added("header"))[0].digest


def test_the_bytes_format_has_one_entry() -> None:
    assert compare_bytes(b"a", b"a") == []
    [found] = compare_bytes(b"a", b"b")
    assert (found.kind, found.method, found.path) == ("differs", "", "")
    assert found.digest != compare_bytes(b"c", b"b")[0].digest


BOMB = "openapi: 3.0.0\npaths: {}\na0: &a0 [x,x,x,x,x,x,x,x,x]\n" + "".join(
    f"a{i}: &a{i} [{','.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 10)
)
MERGE_BOMB = "openapi: 3.0.0\npaths: {}\na0: &a0 {k: v}\n" + "".join(
    f"a{i}: &a{i} {{<<: [{','.join([f'*a{i - 1}'] * 9)}]}}\n" for i in range(1, 12)
)


@pytest.mark.parametrize(
    "text",
    [
        "a: [",
        "",
        "- 1",
        "swagger: '2.0'\npaths: {}",
        "openapi: 3.0.0",
        "openapi: 3.0.0\npaths: []",
        "openapi: 3.0.0\npaths: {/a: 3}",
        "openapi: 3.0.0\npaths: {/a: {get: 3}}",
        "openapi: 3.0.0\npaths: {}\nx: &a {y: *a}",
        "openapi: 3.0.0\npaths: {}\nx: " + "[" * 5000 + "]" * 5000,
        "openapi: 3.0.0\npaths: {}\nx: !!python/object/apply:os.system [id]",
        BOMB,
        MERGE_BOMB,
    ],
    ids=[
        "syntax",
        "empty",
        "list",
        "swagger 2",
        "no paths",
        "paths list",
        "path not a mapping",
        "operation not a mapping",
        "alias into itself",
        "too deep",
        "python tag",
        "alias bomb",
        "merge bomb",
    ],
)
def test_a_file_that_is_no_openapi_3_document_is_an_error(text: str) -> None:
    with pytest.raises(ContractError):
        parse_openapi(text.encode(), "source")


def test_a_parse_error_does_not_quote_the_file() -> None:
    with pytest.raises(ContractError) as caught:
        parse_openapi(b"secret-value: [", "copy")
    assert "secret-value" not in str(caught.value) and "copy" in str(caught.value)
