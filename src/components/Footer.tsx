import { Sparkles } from "lucide-react";

const Footer = () => {
  return (
    <footer className="py-12 border-t border-border">
      <div className="container px-4">
        <div className="flex flex-col md:flex-row items-center justify-between gap-6">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-primary to-cyan-300 flex items-center justify-center">
              <Sparkles className="w-4 h-4 text-primary-foreground" />
            </div>
            <span className="font-bold">AI Co‑Founder</span>
          </div>
          
          <p className="text-sm text-muted-foreground">
            © {new Date().getFullYear()} AI Business Co‑Founder. All rights reserved.
          </p>
        </div>
      </div>
    </footer>
  );
};

export default Footer;
