#!/bin/sh
# The stock oosplash requires writable /tmp or /var/tmp. Keep the socket in
# the lease's private HOME. Its full UUID path would exceed Linux sun_path.
socket_dir=$HOME
if [ ! -d "$socket_dir" ] || [ ! -w "$socket_dir" ]; then
    # Some callers override HOME for a new profile. TMPDIR is lease-local too.
    socket_dir=${TMPDIR:-.}
fi
exec 9<"$socket_dir"
export OSL_SOCKET_PATH=/proc/self/fd/9
convert=false
explicit_profile=false
for arg do
    case "$arg" in
        --convert-to|--convert-to=*) convert=true ;;
        -env:UserInstallation=*) explicit_profile=true ;;
    esac
done

# Parallel conversions in one lease must not contend for the same profile.
# Keep caller-managed profiles intact and keep the new one across restart 81.
if "$convert" && ! "$explicit_profile"; then
    profile=$(mktemp -d /proc/self/fd/9/.lo-profile-XXXXXXXX) || {
        echo "[office-conversion-failed] Cannot create private profile" >&2
        exit 1
    }
    trap 'rm -rf -- "$profile"' EXIT
    set -- "-env:UserInstallation=file://$profile" "$@"
fi

office=/usr/lib/libreoffice/program/soffice.bin
"$office" "$@"
status=$?
# A fresh profile may request one normal restart (EXITHELPER_NORMAL_RESTART).
if [ "$status" -eq 81 ]; then
    "$office" "$@"
    status=$?
fi
if "$convert" && [ "$status" -ne 0 ]; then
    echo "[office-conversion-failed] LibreOffice exited with status $status. Check source, output and profile paths." >&2
fi
exit "$status"
