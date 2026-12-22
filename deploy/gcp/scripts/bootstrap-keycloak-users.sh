#!/bin/sh
# Run on GCP, after Keycloak is ready. Refuses to overwrite credentials or users.
set -eu
umask 077
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
file="$HOME/deploy/gcp-credentials.txt"
envfile=${GCP_ENV_FILE:-$HOME/deploy/gcp.env}
[ ! -e "$file" ] || { printf '%s\n' 'Credentials file already exists; refusing to overwrite.' >&2; exit 1; }
mkdir -p "$HOME/deploy"
# Exclusively create the file before provisioning so a partial run cannot silently overwrite it.
(set -C; : > "$file")
chmod 600 "$file"
compose() { docker compose --env-file "$envfile" -f "$root/deploy/gcp/compose.yml" "$@"; }
# Authenticate inside the container using its existing bootstrap environment.
compose exec -T keycloak sh -c '/opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" >/dev/null' >/dev/null
test_paciente_id=${TEST_PACIENTE_ID:-60000000-0000-0000-0000-000000000001}
for role in ADMIN ODONTOLOGO RECEPCIONISTA CAJERO PACIENTE; do
  user="test_$(printf '%s' "$role" | tr '[:upper:]' '[:lower:]')"
  password=$(openssl rand -hex 24)
  # Persist before each operation so a failure cannot lose an already-set password.
  printf '%s %s %s\n' "$user" "$role" "$password" >> "$file"
  if [ "$role" = "PACIENTE" ]; then
    compose exec -T keycloak /opt/keycloak/bin/kcadm.sh create users -r dental-erp -s "username=$user" -s enabled=true -s firstName=Carlos -s lastName=Justiniano -s "email=$user@dental.test" -s emailVerified=true -s "attributes.paciente_id=[\"$test_paciente_id\"]" >/dev/null
  else
    compose exec -T keycloak /opt/keycloak/bin/kcadm.sh create users -r dental-erp -s "username=$user" -s enabled=true -s firstName=Test -s "lastName=$role" -s "email=$user@dental.test" -s emailVerified=true >/dev/null
  fi
  compose exec -T keycloak /opt/keycloak/bin/kcadm.sh set-password -r dental-erp --username "$user" --new-password "$password" >/dev/null
  compose exec -T keycloak /opt/keycloak/bin/kcadm.sh add-roles -r dental-erp --uusername "$user" --rolename "$role" >/dev/null
done

# Provision confidential service-account client ms-erp-admin for patient account provisioning in MS1
admin_client_secret=$(openssl rand -hex 32)
printf 'client:ms-erp-admin SERVICE_ACCOUNT %s\n' "$admin_client_secret" >> "$file"
compose exec -T keycloak /opt/keycloak/bin/kcadm.sh create clients -r dental-erp \
  -s clientId=ms-erp-admin \
  -s enabled=true \
  -s protocol=openid-connect \
  -s publicClient=false \
  -s standardFlowEnabled=false \
  -s implicitFlowEnabled=false \
  -s directAccessGrantsEnabled=false \
  -s serviceAccountsEnabled=true \
  -s "secret=$admin_client_secret" >/dev/null
compose exec -T keycloak /opt/keycloak/bin/kcadm.sh add-roles -r dental-erp \
  --uusername service-account-ms-erp-admin \
  --cclientid realm-management \
  --rolename manage-users --rolename view-users --rolename query-users >/dev/null

printf '%s\n' 'Test users and ms-erp-admin service client created; credentials stored in the protected file.'
