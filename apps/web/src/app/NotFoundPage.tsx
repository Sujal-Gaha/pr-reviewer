import { Link } from "react-router";
import { Button } from "../components/ui/Button";
import { Card, CardContent } from "../components/ui/Card";

export function NotFoundPage() {
  return (
    <Card className="my-16 max-w-lg mx-auto text-center border-dashed">
      <CardContent className="py-12 flex flex-col items-center">
        <span className="text-4xl font-extrabold text-emerald-400 mb-2">
          404
        </span>
        <h2 className="text-lg font-bold text-white mb-2">Page Not Found</h2>
        <p className="text-xs text-slate-400 max-w-xs mb-6">
          The requested page or review session route does not exist.
        </p>
        <Link to="/">
          <Button variant="primary">Return to Dashboard</Button>
        </Link>
      </CardContent>
    </Card>
  );
}
