/**
 * Type-level tests of the generated collections contract (Block 4.2), checked by
 * `typecheck` (`tsc --noEmit`); nothing here runs. They import the package
 * through its public entry point, as a consumer would.
 */
import type { components, operations, paths } from "@aiel/api-contract";

type Equal<A, B> =
  (<T>() => T extends A ? 1 : 2) extends <T>() => T extends B ? 1 : 2 ? true : false;
type Expect<T extends true> = T;

type JsonResponse<
  O extends { responses: object },
  S extends keyof O["responses"],
> = O["responses"][S] extends { content: { "application/json": infer B } } ? B : never;

type Schemas = components["schemas"];
type ListCollections = operations["list_own_collections_api_v1_collections_get"];
type CreateCollection = operations["create_collection_api_v1_collections_post"];
type GetCollection =
  operations["get_own_collection_api_v1_collections__collection_id__get"];
type RenameCollection =
  operations["rename_own_collection_api_v1_collections__collection_id__patch"];

// The collection paths expose exactly the approved methods: list and create,
// read and rename. Deletion is deferred to Block 4.4.
export type CollectionsPathOperations = Expect<
  Equal<
    NonNullable<paths["/api/v1/collections"]["get"]> |
      NonNullable<paths["/api/v1/collections"]["post"]>,
    ListCollections | CreateCollection
  >
>;
export type CollectionPathOperations = Expect<
  Equal<
    NonNullable<paths["/api/v1/collections/{collection_id}"]["get"]> |
      NonNullable<paths["/api/v1/collections/{collection_id}"]["patch"]>,
    GetCollection | RenameCollection
  >
>;
export type NoCollectionDeletion = Expect<
  Equal<paths["/api/v1/collections/{collection_id}"]["delete"], undefined>
>;
export type NoCollectionPut = Expect<
  Equal<paths["/api/v1/collections/{collection_id}"]["put"], undefined>
>;

// Successful bodies are the published models.
export type CreatedBody = Expect<
  Equal<JsonResponse<CreateCollection, 201>, Schemas["CollectionView"]>
>;
export type PageBody = Expect<
  Equal<JsonResponse<ListCollections, 200>, Schemas["CollectionPage"]>
>;
export type ReadBody = Expect<
  Equal<JsonResponse<GetCollection, 200>, Schemas["CollectionView"]>
>;
export type RenamedBody = Expect<
  Equal<JsonResponse<RenameCollection, 200>, Schemas["CollectionView"]>
>;

// The request body is the name only; an owner is never sent by a client.
export type NameBodyIsTheNameOnly = Expect<
  Equal<Schemas["CollectionName"], { name: string }>
>;
export type CollectionViewHoldsNoOwner = Expect<
  Equal<
    keyof Schemas["CollectionView"],
    "id" | "name" | "created_at" | "updated_at"
  >
>;

// Errors use the knowledge envelope: not found, demo read-only and validation.
export type NotFoundBody = Expect<
  Equal<JsonResponse<GetCollection, 404>, Schemas["KnowledgeErrorResponse"]>
>;
export type ReadOnlyBody = Expect<
  Equal<JsonResponse<CreateCollection, 403>, Schemas["KnowledgeErrorResponse"]>
>;
export type ValidationBody = Expect<
  Equal<JsonResponse<RenameCollection, 422>, Schemas["KnowledgeErrorResponse"]>
>;
