# Deploy the static website

[Developer guide](../docs/README.md) · [Data pipeline](DATA-PIPELINE.md) · [Subscription migration](../docs/MIGRATION.md)

1. Build the new frontend from a verified snapshot with the public HTTPS base URL. The base URL includes the path prefix if the site is mounted under one.
2. Verify the candidate release's homepage, rankings, month view, assets, `health.json` and sample ICS files.
3. Publish the generated directory using a versioned release directory and switch the site's document root atomically. Serve `/ics/` with the `text/calendar` content type. The included [nginx configuration](nginx.conf) is a starting point for a standalone static host.
4. Keep the last verified release available for rollback. Keep existing subscription routes accessible as described in the [migration guide](../docs/MIGRATION.md).

The build selection for recurring publishing is `SNOOKER_ALMANAC_FRONTEND=new`. The server scripts have host-specific defaults, so supply the destination, base URL and source appropriate to the deployment.
