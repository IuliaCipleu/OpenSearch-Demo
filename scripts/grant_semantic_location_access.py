import argparse
import sys

from configure_location_user import DEFAULT_INDEX, load_password, request_opensearch


def main():
    parser = argparse.ArgumentParser(
        description="Grant a location reader DLS-protected access to the semantic index."
    )
    parser.add_argument("--location", required=True, help="Sensor location, e.g. kitchen")
    parser.add_argument("--index", default="uci-location-readings-semantic")
    parser.add_argument("--role", help="Override the default location_<location>_reader role")
    parser.add_argument("--url", default="https://localhost:9200")
    parser.add_argument("--admin-user", default="admin")
    parser.add_argument("--insecure", action="store_true", help="Skip verification for the local demo certificate")
    args = parser.parse_args()
    role = args.role or f"location_{args.location}_reader"
    try:
        password = load_password()
        status, result = request_opensearch(
            args.url, f"/_plugins/_security/api/roles/{role}", "GET",
            args.admin_user, password, insecure=args.insecure,
        )
        if status != 200 or not result or role not in result:
            raise ValueError(f"Could not read OpenSearch role {role!r} (HTTP {status}).")
        role_body = result[role]
        permissions = role_body.setdefault("index_permissions", [])
        dls = '{"term":{"location":"' + args.location.replace('"', '') + '"}}'
        for permission in permissions:
            if args.index in permission.get("index_patterns", []) and permission.get("dls") == dls:
                print(f"Role {role!r} already has DLS-protected access to {args.index!r}.")
                return 0
        permissions.append({
            "index_patterns": [args.index],
            "dls": dls,
            "allowed_actions": ["read"],
        })
        status, result = request_opensearch(
            args.url, f"/_plugins/_security/api/roles/{role}", "PUT",
            args.admin_user, password, role_body, args.insecure,
        )
        if status not in (200, 201):
            raise ValueError(f"OpenSearch did not update role {role!r} (HTTP {status}): {result}")
        print(f"Granted role {role!r} read access to {args.index!r}, filtered to location={args.location!r}.")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
