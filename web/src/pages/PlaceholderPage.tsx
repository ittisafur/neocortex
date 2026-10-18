import { useLocation } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

/** Stub for routes owned by sibling agents — replace with real page modules. */
export function PlaceholderPage() {
  const { pathname } = useLocation();

  return (
    <Card className="reveal">
      <CardHeader>
        <Badge variant="signal" className="w-fit">
          Coming soon
        </Badge>
        <CardTitle className="mt-2">Section under construction</CardTitle>
        <CardDescription>
          This route is wired in the shell. A sibling agent owns the feature UI.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <p className="font-mono text-sm text-ink/70">{pathname}</p>
      </CardContent>
    </Card>
  );
}
