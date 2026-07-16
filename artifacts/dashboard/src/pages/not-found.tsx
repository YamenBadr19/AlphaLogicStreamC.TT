import { AlertCircle, FileQuestion } from "lucide-react";
import { Link } from "wouter";

export default function NotFound() {
  return (
    <div className="flex flex-col items-center justify-center min-h-[60vh] text-center px-4">
      <div className="bg-destructive/10 p-4 rounded-full mb-6">
        <AlertCircle className="h-12 w-12 text-destructive" />
      </div>
      <h1 className="text-4xl font-black uppercase tracking-tight text-foreground mb-2">Sector Not Found</h1>
      <p className="text-muted-foreground max-w-md mx-auto mb-8 font-mono text-sm">
        The requested module or interface path could not be located in the current environment configuration.
      </p>
      <Link href="/" className="px-6 py-3 rounded-md bg-primary text-primary-foreground font-bold uppercase tracking-wider text-sm transition-colors hover:bg-primary/90 flex items-center gap-2">
        Return to Dashboard
      </Link>
    </div>
  );
}
