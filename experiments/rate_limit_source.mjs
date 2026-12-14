// Offline-only classifier. Input must already be decoded by a strict JSON parser.
// No retry, network, credentials, or raw provider text output.
export function classify429(status, decoded) {
  if (status !== 429) return "NOT_429";
  const source = decoded?.error?.metadata?.limit_source;
  switch (source) {
    case "openrouter_free_tier_per_minute": return "HTTP_429_ACCOUNT_MINUTE";
    case "upstream_provider_shared_pool": return "HTTP_429_PROVIDER_POOL";
    default: return "HTTP_429_UNKNOWN";
  }
}
export function nextStep(code) {
  switch (code) {
    case "HTTP_429_ACCOUNT_MINUTE": return "RECONCILE_AND_WAIT_FOR_RESET";
    case "HTTP_429_PROVIDER_POOL": return "RECONCILE_AND_REVIEW_ALLOWED_ROUTE";
    default: return "PRESERVE_AND_INVESTIGATE";
  }
}
export function selftest() {
  const cases = [
    [429, {error:{metadata:{limit_source:"openrouter_free_tier_per_minute"}}}, "HTTP_429_ACCOUNT_MINUTE"],
    [429, {error:{metadata:{limit_source:"upstream_provider_shared_pool"}}}, "HTTP_429_PROVIDER_POOL"],
    [429, {error:{metadata:{limit_source:"openrouter_free_tier_per_day"}}}, "HTTP_429_UNKNOWN"],
    [429, {error:{message:"upstream_provider_shared_pool"}}, "HTTP_429_UNKNOWN"],
    [429, {error:{metadata:{limit_source:"upstream_provider_shared_pool SECRET"}}}, "HTTP_429_UNKNOWN"],
    [429, {error:{metadata:{limit_source:["upstream_provider_shared_pool"]}}}, "HTTP_429_UNKNOWN"],
    [429, null, "HTTP_429_UNKNOWN"],
    [429, {}, "HTTP_429_UNKNOWN"],
    [429, {error:{metadata:null}}, "HTTP_429_UNKNOWN"],
    [404, {error:{metadata:{limit_source:"upstream_provider_shared_pool"}}}, "NOT_429"],
    ["429", {error:{metadata:{limit_source:"upstream_provider_shared_pool"}}}, "NOT_429"]
  ];
  let count=0;
  for (const [status,obj,want] of cases) {
    if (classify429(status,obj)!==want) throw Error("classification");
    count++;
  }
  for (const [code,want] of [["HTTP_429_ACCOUNT_MINUTE","RECONCILE_AND_WAIT_FOR_RESET"],["HTTP_429_PROVIDER_POOL","RECONCILE_AND_REVIEW_ALLOWED_ROUTE"],["HTTP_429_UNKNOWN","PRESERVE_AND_INVESTIGATE"],["SECRET","PRESERVE_AND_INVESTIGATE"]]) {
    if (nextStep(code)!==want) throw Error("next step");
    count++;
  }
  return count;
}
