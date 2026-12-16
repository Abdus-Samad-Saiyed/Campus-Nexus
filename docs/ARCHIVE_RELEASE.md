# Archive and feedback release

## Database and file access

Pause archive writes while applying migrations. The vote migration recalculates cached counts from stored votes and chooses initial samples from the previously public deck. Staff can curate samples in Django admin. Keep media behind Django or equivalent authorization at the origin. Purge any cached original attachment responses from the edge during rollout. Preview derivatives are generated on demand and stored under the media volume. Run the warm_perpetuate_previews Django management command before enabling public traffic to prebuild the sample images. The uploaded files remain the source for ZIP and individual downloads.

## Private GitHub triage

Install a GitHub App with Issues read and write access on the private triage repository. Configure NEXUS_GITHUB_TRIAGE_REPO, NEXUS_GITHUB_REPORT_NAMESPACE, NEXUS_GITHUB_APP_ID, NEXUS_GITHUB_INSTALLATION_ID and NEXUS_GITHUB_APP_KEY_FILE in the runtime environment. Use a unique namespace per deployment. Store the key outside the checkout with access limited to the worker account.

Run the sync_bug_issues Django management command periodically. The application queues new bug reports when it saves them. The ticket contains the category and report reference. Staff open Campus Nexus for the full report. After an ambiguous create response, the worker searches for the reference. If it remains missing, verify the repository before clearing the delivery record's confirmation flag.

## CI and deployment

The release workflow runs CI, publishes a digest-pinned image and deploys to staging. Production promotion uses the same digest. Staging must contain a public image or PDF sample. Its deploy command verifies stored vote totals and fetches the public derivative, then requires guest denials for all original routes. Configure GitHub environments named staging and production, protect production with required reviewers, and set DEPLOY_HOST, DEPLOY_USER and PUBLIC_HEALTH_URL on each environment. Configure DEPLOY_SSH_KEY and DEPLOY_KNOWN_HOSTS as environment secrets. Use the public HTTPS JSON health endpoint.

The host script targets the Docker Compose deployment on Linux. Install campus-nexus-deploy as an administrator-owned command and restrict the SSH key to that entry point. The forced command reads the SSH command and accepts only digests from the configured image repository. Set CAMPUS_RELEASE_REPOSITORY, CAMPUS_RELEASE_DIRECTORY and CAMPUS_RELEASE_HEALTH_URL in administrator-owned /etc/campus-nexus/release.env. Give the deployment account registry read access and access to its Compose project. Provision PostgreSQL, Redis, and the mounted environment and media separately. Keep staging and production data separate.

The host script records the image after a successful health check and can restore the previous image after a failed release. Take a database backup before migrations. Roll forward or restore the database separately if the previous image cannot use the upgraded schema. Native Windows deployments can continue using the Windows launcher.
