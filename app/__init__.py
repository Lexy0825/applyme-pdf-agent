"""ApplyMe PDF Agent.

An isolated HTTP service that owns every PDF concern:

* ``GET /health`` — liveness plus whether OCR is available.
* ``POST /v1/extract`` — sanitise an uploaded CV and return a normalised
  structure with provenance and confidence.
* ``POST /v1/render`` — turn a normalised CV version into a fresh PDF.

The service holds no user session, no database credentials and no LLM key, and
it never writes document content to logs.
"""

__all__ = ["__version__"]

__version__ = "0.1.0"
