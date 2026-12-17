prod_severity = {
    "service_down": "SEV1",
    "disk_full": "SEV2",
    "cpu_high": "SEV3"  
}

def get_severity(env, problem):
    if env == "dev":
        return "SEV4"

    severity = prod_severity.get(problem)
    if severity is None:
        return None
    return severity

if __name__ == "__main__":
    pairs= [("prod", "service_down"), ("prod", "disk_full"), ("prod", "cpu_high"), ("dev", "cpu_high"), ("prod", "banana")]
    for env, problem in pairs:
        result = get_severity(env, problem)
        print(env, problem, result)




    
    