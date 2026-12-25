from shared.integrations.ats.ashby import Ashby
from shared.integrations.ats.base import AtsClient
from shared.integrations.ats.greenhouse import Greenhouse
from shared.integrations.ats.lever import Lever

# Keyed by companies.ats
ATS_CLIENTS: dict[str, AtsClient] = {
    "ashby": Ashby(),
    "greenhouse": Greenhouse(),
    "lever": Lever(),
}
