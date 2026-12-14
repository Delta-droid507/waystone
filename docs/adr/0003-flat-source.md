# 0003 · Map the Python package directly to src

Accepted on 2026-12-14.

## Context

The project ships one Python package. A second directory named after the product added navigation depth. Moving documentation had previously affected store discovery.

## Decision

Keep modules directly under `src/`. Configure setuptools to map the public package `waystone` to that directory. Discover the editable installation from the module path and the project manifest. Keep the explicit root override.

## Consequences

Existing installed imports and console commands keep their names after reinstalling. The checkout can run the standard-library tests directly. Documentation moves have no role in selecting a store.
