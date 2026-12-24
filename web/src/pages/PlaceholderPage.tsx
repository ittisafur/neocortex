import { useLocation } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";

/** Stub for routes owned by sibling agents — replace with real page modules. */
export function PlaceholderPage() {
  const { pathname } = useLocation();

  return (
    <Card className="reveal">
      <CardHeader>
        <Badge variant="signal" className="w-fit">
          Coming soon
        </Badge>
        <h1 className="font-display mt-2 text-lg font-semibold tracking-tight text-foreground">
          This section is not ready yet
        </h1>
        <CardDescription>
          The rest of the app is available from the menu. Check back later for this page.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground">
          You asked for <span className="font-mono text-foreground">{pathname}</span>.
        </p>
      </CardContent>
    </Card>
  );
}
