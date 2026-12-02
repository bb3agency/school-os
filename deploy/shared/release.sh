#!/usr/bin/env bash
# Bring the shared tier (ECS) to one release: migrate -> what the release steps will change -> roll every
# service -> check that no release step is left (docs/10 §8.2; FR-REL-006). Run by deploy-staging.yml and release.yml
# with the deploy role; the dedicated tier has its own deploy/dedicated/scripts/upgrade.sh.
#
# Environment (every value required):
#   CLUSTER         ECS cluster
#   SERVICES        space-separated service names, the API first (the one-off tasks reuse its network
#                   configuration). A service's task definition family has its name (modules/ecs_service).
#   MIGRATE_FAMILY  task definition family of the migrate task; the release steps run in it too, with
#                   another command: it has the api image, sos_app's and the migrator's addresses,
#                   and it is the only family the deploy role may run.
#   API_IMAGE WORKER_IMAGE WEB_IMAGE   full image references (tag or digest) of this release
#   RELEASE         what the containers report as their version (SOS_VERSION)
# Optional:
#   RELEASE_STEPS   check (default): only say what is left; an operator applies it (ADR-0026 decision 5: on
#                   the shared tier people run the role sync), and the release is red until then.
#                   apply: also run the steps, the roles before the restart and the rest after it.
#
# Every task definition is rendered from the family's NEWEST revision, not from the one the service
# runs: Terraform registers a revision for each setting or secret it changes and leaves the rolling
# to this script. All of them are registered before anything else happens, so a wrong name or address stops
# the release while nothing has changed. Safe to run again after any failure: each step finds what is done.
set -euo pipefail

: "${CLUSTER:?}" "${SERVICES:?}" "${MIGRATE_FAMILY:?}" "${API_IMAGE:?}" "${WORKER_IMAGE:?}" "${WEB_IMAGE:?}" "${RELEASE:?}"
steps="${RELEASE_STEPS:-check}"
[[ $steps == check || $steps == apply ]] || {
  echo "::error::RELEASE_STEPS must be check or apply"
  exit 2
}
read -r -a svcs <<<"$SERVICES"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fail() {
  echo "::error::$*"
  exit 1
}

# render <family>: register a revision with this release's images and version; print its ARN. An
# image is replaced only in our own repositories (sidecars from other registries stay); a definition without
# one would leave the old code running under a green release, so that is an error.
render() {
  local out="$work/td-$1.json"
  aws ecs describe-task-definition --task-definition "$1" --output json |
    jq --arg api "$API_IMAGE" --arg worker "$WORKER_IMAGE" --arg web "$WEB_IMAGE" --arg version "$RELEASE" '
      def repo: sub("(@sha256:[0-9a-f]+)$"; "") | sub(":[^:/]+$"; "");
      [$api, $worker, $web] as $images
      | .taskDefinition
      | if any(.containerDefinitions[]; (.image | repo) as $mine | any($images[]; repo == $mine)) then . else
          error("\(.family) uses none of the images of this release (is the registry variable right?)")
        end
      | .containerDefinitions |= map(
          (.image | repo) as $mine
          | ([$images[] | select((. | repo) == $mine)] | first) as $new
          | if $new == null then . else
              .image = $new
              | .environment = [(.environment // [])[]
                  | if .name == "SOS_VERSION" then .value = $version else . end]
            end)
      | del(.taskDefinitionArn, .revision, .status, .requiresAttributes,
            .compatibilities, .registeredAt, .registeredBy, .deregisteredAt)' >"$out" || return 1
  aws ecs register-task-definition --cli-input-json "file://$out" \
    --query 'taskDefinition.taskDefinitionArn' --output text
}

# one_off <label> <shell command, empty for the migrations> <hint>: run the migrate task and fail unless it exits 0.
one_off() {
  local label="$1" command="$2" on_failure="$3" task bad
  local -a overrides=()
  if [[ -n $command ]]; then
    overrides=(--overrides "$(jq -nc --arg c "$command" '{containerOverrides: [{name: "app", command: [$c]}]}')")
  fi
  task=$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$migrate_td" \
    --launch-type FARGATE --network-configuration "$net" --started-by "release-${GITHUB_RUN_ID:-manual}" \
    "${overrides[@]}" --query 'tasks[0].taskArn' --output text)
  [[ -n $task && $task != None ]] || fail "the task '$label' could not be started"
  echo "$label: $task"
  # The waiter polls for 10 minutes; twice more for a long migration.
  aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$task" ||
    aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$task" ||
    aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$task" ||
    fail "'$label' did not end in 30 minutes and may still run ($task). Wait until that task has stopped before you run this again. $on_failure"
  aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$task" \
    --query 'tasks[0].{stopped:stoppedReason,containers:containers[].{name:name,exit:exitCode,reason:reason}}' \
    --output json | tee "$work/task.json"
  bad=$(jq '[.containers[] | select(.exit != 0)] | length' <"$work/task.json")
  [[ $bad == 0 ]] || fail "'$label' failed; see the log group of the migrate task. $on_failure"
}

net=$(aws ecs describe-services --cluster "$CLUSTER" --services "${svcs[0]}" \
  --query 'services[0].networkConfiguration' --output json)
migrate_td=$(render "$MIGRATE_FAMILY") || fail "no new revision of $MIGRATE_FAMILY. Nothing was changed."
declare -A rolled=()
for svc in "${svcs[@]}"; do
  rolled[$svc]=$(render "$svc") || fail "no new revision of $svc. Nothing was changed."
done

one_off "migrations" "" "The services were NOT updated."
if [[ $steps == apply ]]; then
  # New grants first: the new code needs them, the running code ignores what it does not know.
  one_off "release steps before the restart" "python -m app.release apply --before-restart" \
    "The services were NOT updated."
else
  # The dry run, in the log: 1 = there is something to do, anything above means it could not run.
  one_off "what the release steps will change" "python -m app.release check || [ \$? -eq 1 ]" \
    "The services were NOT updated."
fi

for svc in "${svcs[@]}"; do
  echo "$svc -> ${rolled[$svc]}"
  aws ecs update-service --cluster "$CLUSTER" --service "$svc" --task-definition "${rolled[$svc]}" \
    --query 'service.serviceName' --output text
done
aws ecs wait services-stable --cluster "$CLUSTER" --services "${svcs[@]}" ||
  aws ecs wait services-stable --cluster "$CLUSTER" --services "${svcs[@]}" ||
  fail "the services did not settle in 20 minutes: look at their events in ECS (old and new tasks may both run), then run this again."
# The circuit breaker rolls a failed deployment back, and the service is then "stable" on the
# previous release: compare what runs with what was asked for.
back=()
for svc in "${svcs[@]}"; do
  now=$(aws ecs describe-services --cluster "$CLUSTER" --services "$svc" \
    --query "services[0].deployments[?status=='PRIMARY'] | [0].taskDefinition" --output text)
  [[ $now == "${rolled[$svc]}" ]] || back+=("$svc")
done
((${#back[@]} == 0)) || fail "rolled back to the previous release: ${back[*]}. The database stays migrated; the previous release works on it."

# Only now is no older worker left (documents indexed again would keep the old rules).
if [[ $steps == apply ]]; then
  one_off "release steps after the restart" "python -m app.release apply && python -m app.release check" \
    "The new release runs; fix the cause and run this again."
else
  one_off "check that no release step is left" "python -m app.release check" \
    "The new release runs; an operator runs python -m app.release apply (docs/10 §8.2), then re-run this job."
fi
echo "release $RELEASE is complete"
