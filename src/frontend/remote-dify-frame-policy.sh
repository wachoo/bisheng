#!/bin/sh
set -eu

origins=${BS_REMOTE_DIFY_ORIGINS:-}
[ -n "$origins" ] || exit 0

policy_dir=/etc/nginx/bisheng-remote-dify
mkdir -p "$policy_dir"
temporary_map=$(mktemp "$policy_dir/.origins.XXXXXX")
trap 'rm -f "$temporary_map"' EXIT

# Pass the value as data and permit only HTTP(S) origins in nginx syntax.
if ! printf '%s\n' "$origins" | awk '
    function emit(key, omit_host,    approved, i) {
        for (i = 1; i <= count; i++) {
            if (host[i] != omit_host) approved = approved " " origin[i]
        }
        if (approved == "") approved = sprintf(" %cnone%c", 39, 39)
        printf "%s \"frame-src%s\";\n", key, approved
    }
    NR > 1 { invalid = 1 }
    {
        for (i = 1; i <= NF; i++) {
            value = tolower($i)
            if (value !~ /^https?:\/\/([a-z0-9.-]+|\[[0-9a-f:.]+\])(:[0-9]+)?$/) {
                invalid = 1
                continue
            }
            default_port = (value ~ /^https:/ ? 443 : 80)
            if (match(value, /:[0-9]+$/)) {
                port = substr(value, RSTART + 1) + 0
                if (port < 1 || port > 65535) invalid = 1
                value = substr(value, 1, RSTART - 1) (port == default_port ? "" : ":" port)
            }
            if (!seen[value]++) {
                origin[++count] = value
                hostname = value
                sub(/^https?:\/\//, "", hostname)
                sub(/:[0-9]+$/, "", hostname)
                host[count] = hostname
                embedded_hosts[hostname] = 1
            }
        }
    }
    END {
        if (invalid) exit 1
        if (!count) exit
        emit("default", "")
        # Cookies are scoped by host, including when the ports differ.
        for (hostname in embedded_hosts) emit("\"" hostname "\"", hostname)
    }' > "$temporary_map"; then
    echo "BS_REMOTE_DIFY_ORIGINS must contain only space-separated HTTP or HTTPS origins" >&2
    exit 1
fi
mv "$temporary_map" "$policy_dir/origins.map"
