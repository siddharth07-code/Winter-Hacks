# Qyphra cryptographic dependency graph

```bash
qyphra graph path/to/repository --pretty --output graph.json
qyphra graph repository.zip --impact src/crypto.py --output graph.json --graphml graph.graphml
```

Each `--impact` accepts an indexed repository-relative file path or a node ID
from the JSON export. Repeat the option to compare several subjects. The
default JSON includes nodes, edges, strongly connected components, and the
migration order. Impact queries add a breakdown for each selected subject.
The GraphML export contains the same directed nodes and edges. Its `data`
attributes contain JSON with provenance and relationship details.

Python callers can use `ecdat.graph.graph_path(...)` for a typed
`GraphReport`, `report.to_dict()` for JSON-compatible data, and
`ecdat.graph.graphml(report)` for GraphML. Nodes expose `id`, `type`, and
`data`. Edges also expose `source` and `target`. A React Flow consumer can
assign positions and register renderers for these node and edge types.

## Relationships and direction

- **`imports`** goes from the importing module to the imported module,
  external library, or unresolved dependency. Repeated import statements keep
  separate evidence edges.
- **`defined_in`** goes from an internal module to each source file that
  contributes to it. A Go package can span files, and a Java source file can
  define multiple types.
- **`contains_operation`** and **`contains_certificate`** go from a file to
  its cryptographic evidence. Operation edges identify the observed algorithm
  or configured protocol. Certificate edges distinguish the subject key from
  the issuer's certificate signature.
- **`assessed_by`** connects an operation or certificate to its assessment.
  The assessment ID is `<finding_id>/<role>`. It identifies the same record in
  Phase 4, and the occurrence reference is `occurrence/<finding_id>` from the
  CBOM. A certificate fingerprint identifies the asset across file encodings.

**Confirmed** import targets have one direct match under the documented
repository rules. **Inferred** targets rely on a path convention, a recognized
external name, or import syntax with uncertain binding. **Unresolved** targets
retain the import site without choosing a destination. The respective
confidence values are 1.0, 0.65, and 0.0. They describe the strength of the
static match. Scanner-backed relationships retain the scanner's
finding confidence where applicable. Evidence contains relative paths,
line and column numbers, and safe identifiers. The graph exports no full
source excerpts, certificate bytes, or private-key bytes.

## Resolution coverage

- **Python** supports explicit relative imports and absolute names under the
  repository root or conventional `src/` root. A name after `from … import`
  can match a submodule, which is marked inferred because it may be an
  exported attribute. Common standard-library names and matching package
  declarations in a nearby `pyproject.toml` or `requirements.txt` identify
  inferred external dependencies. Custom import hooks and installed package
  contents are outside this model.
- **JavaScript and TypeScript** support literal imports, re-exports, dynamic
  import expressions with literal specifiers, and CommonJS `require()`.
  Resolution considers extensions, directory `index` files, and literal
  `baseUrl` and `paths` in the nearest strict-JSON `tsconfig.json`.
  Node built-ins and npm-style bare package names are inferred external.
  Computed imports, package export maps, inherited TypeScript settings, and
  bundler-specific resolution can require review.
- **Java** supports explicitly qualified imports of local top-level types and
  static imports naming such types. Common JDK namespaces identify inferred
  external dependencies. Local package wildcards, nested types, and classpath
  lookups remain unresolved.
- **Go** groups files by directory and package. A local `go.mod` module path
  resolves package imports. Cross-module matches in the same repository,
  common standard-library namespaces, and external-looking package paths are
  inferred. Build tags, workspace replacements, and platform-specific variants
  need separate build context.

## Impact and migration order

Impact follows import edges forward for dependencies and backward for
dependents. Indirect lists exclude direct neighbors. Selecting an algorithm,
operation, or assessment first identifies the owning files and modules.
An unresolved import is reported as a boundary. It adds no traversal edge.
The structural blast radius includes the subject's seed modules and all
reachable importing modules. A confirmed-only traversal is also reported.
For example, if `entry` imports `adapter` and `adapter` imports `crypto_core`,
the blast radius of an MD5 finding in `crypto_core.py` includes both importers.
This identifies code to review. Runtime impact stays `unknown`; the scanner
has no execution, call-chain, deployment, or service-architecture evidence.

Structural ordering uses internal import edges. NetworkX groups strongly
connected modules, including self-import cycles, and contracts them into a
directed acyclic graph. Dependencies precede importers. Among ready components
the highest Phase 4 score wins, using the maximum score of findings in each
component's source files. Ties use stable labels and IDs. Cycles, equally
ranked ready components, inferred or unresolved imports, and shared source
ownership receive review flags. A cyclic component is one review unit.
The existing `migration_order` field includes every structural component.

The `migration_plan` projection retains assessments by finding and evidence
role. Planned, High, and Immediate assessments with medium or high confidence
are candidates. Low confidence normally sends an assessment to **Insufficient
evidence**. An independently measured undersized RSA subject key remains a
candidate and keeps its finding review flags. Monitor assessments have their own
category. Structural review lists cycles, inferred or unresolved imports, and
ambiguous module ownership.

Candidates cite the original assessment edge, source location, and CBOM
occurrence. Certificate work items group matching fingerprints. Each group
retains its separate subject-key and issuer-signature actions and links to all
original assessments and occurrences. A certificate with an actionable role
counts once, even when several files contain it. Certificates remain outside
the module order. Chain trust and deployment compatibility remain unverified.
A finding mapped
to multiple modules can appear in more than one component and counts once.
The plan retains prerequisite and consumer components reachable by static
imports. These components only carry migration work when they have
candidates. Direct component links retain chains through context-only
components, and candidate groups follow the original dependency-first
ordering. The graph's original import edge IDs provide provenance and
distinguish confirmed, inferred, and unresolved imports. Runtime impact
remains unknown.

## Bounds and cost

Folder indexing skips symlinks and the scanner's ignored paths. ZIP inputs
use the existing extraction safeguards. Default graph limits include 50,000
directory entries, 10,000 input files, 5 MiB per input, and 100 MiB total.
Construction also caps import observations at 30,000, findings at 12,000,
nodes at 50,000, edges at 90,000, and impact queries at 20. Each TypeScript
configuration may contribute up to 256 path mappings or targets.
A limit or unsafe archive fails the command. Recoverable file errors produce
the available graph and status 1. Source code is parsed offline.

After indexing and parsing, SCC detection is linear in graph nodes and edges.
Structural ordering uses a heap over the condensed graph, plus sorting for
stable output. The plan uses two reachability passes over that graph without
materializing transitive paths. Each impact query can traverse the graph once per direction
and confidence view. The graph, evidence, and analyses are held in memory
within the construction limits.
Folder and ZIP exports match when the input has the same relative layout.
