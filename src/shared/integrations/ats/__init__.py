from shared.integrations.ats.ashby import Ashby
from shared.integrations.ats.base import AtsClient
from shared.integrations.ats.greenhouse import Greenhouse

# Keyed by companies.ats. An ATS missing here is skipped by ingest.
ATS_CLIENTS: dict[str, AtsClient] = {
    "ashby": Ashby(),
    "greenhouse": Greenhouse(),
}
