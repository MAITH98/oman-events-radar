import { isRouteErrorResponse, useRevalidator } from "react-router";
import { useI18n } from "../../../shared/i18n";
import { Button } from "../../../shared/ui/Button";

export function ApiErrorState({ message }: { message: string }) {
  const { t } = useI18n();
  const revalidator = useRevalidator();
  const busy = revalidator.state === "loading";
  return (
    <div role="alert" className="hud-panel mx-auto max-w-xl p-6 text-center">
      <p className="font-semibold">{t.common.loadFailed}</p>
      <p className="mt-1 text-sm text-muted">{message}</p>
      <Button variant="primary" onClick={() => revalidator.revalidate()} disabled={busy} className="mt-4">
        {busy ? t.common.retrying : t.common.retry}
      </Button>
    </div>
  );
}

/**
 * Every route's ErrorBoundary for loader failures (see toRouteError in events/api.ts): the API's message in English
 * (its texts are English), the translated generic message in Arabic, and a retry.
 */
export function RouteErrorState({ error }: { error: unknown }) {
  const { t, lang } = useI18n();
  const message = isRouteErrorResponse(error) && lang === "en" ? String(error.data) : t.common.unexpected;
  return <ApiErrorState message={message} />;
}
