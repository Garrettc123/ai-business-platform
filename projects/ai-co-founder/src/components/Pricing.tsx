import { motion } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Clock, Wrench, Headphones, ArrowRight } from "lucide-react";

const Pricing = () => {
  return (
    <section id="pricing" className="py-24 relative">
      <div className="absolute inset-0 bg-gradient-to-b from-transparent via-primary/5 to-transparent" />
      
      <div className="container px-4 relative z-10">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="text-center mb-16"
        >
          <p className="text-primary font-medium mb-4">Investment</p>
          <h2 className="text-3xl md:text-4xl font-bold mb-4">
            Replace $50–150K builds in <span className="text-gradient-secondary">under 45 days</span>
          </h2>
          <p className="text-lg text-muted-foreground max-w-2xl mx-auto">
            You're replacing 200–500 hours of engineering work with a system that can deploy in under an hour once configured.
          </p>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 30 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6, delay: 0.2 }}
          className="max-w-4xl mx-auto"
        >
          {/* Main pricing card */}
          <div className="rounded-3xl border-glow bg-card p-8 md:p-12">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-8 mb-10">
              <div className="text-center md:text-left">
                <p className="text-sm text-muted-foreground uppercase tracking-wider mb-2">Build Fee</p>
                <p className="text-4xl font-bold">
                  <span className="text-gradient-primary">$30,000</span>
                </p>
                <p className="text-sm text-muted-foreground mt-1">starting at</p>
              </div>
              <div className="text-center md:text-left">
                <p className="text-sm text-muted-foreground uppercase tracking-wider mb-2">Platform Fee</p>
                <p className="text-4xl font-bold">
                  <span className="text-gradient-secondary">$3,500</span>
                </p>
                <p className="text-sm text-muted-foreground mt-1">per month</p>
              </div>
              <div className="text-center md:text-left">
                <p className="text-sm text-muted-foreground uppercase tracking-wider mb-2">Revenue Share</p>
                <p className="text-4xl font-bold text-foreground">
                  5–15%
                </p>
                <p className="text-sm text-muted-foreground mt-1">optional, net‑new revenue</p>
              </div>
            </div>

            <div className="border-t border-border pt-8">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-10">
                <div className="flex items-start gap-3">
                  <div className="w-10 h-10 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                    <Clock className="w-5 h-5 text-primary" />
                  </div>
                  <div>
                    <p className="font-medium">30–45 Day Implementation</p>
                    <p className="text-sm text-muted-foreground">Fast, focused delivery</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <div className="w-10 h-10 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                    <Wrench className="w-5 h-5 text-primary" />
                  </div>
                  <div>
                    <p className="font-medium">Dedicated Build</p>
                    <p className="text-sm text-muted-foreground">Your private instance</p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <div className="w-10 h-10 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                    <Headphones className="w-5 h-5 text-primary" />
                  </div>
                  <div>
                    <p className="font-medium">Launch Support</p>
                    <p className="text-sm text-muted-foreground">Strategy & configuration included</p>
                  </div>
                </div>
              </div>

              <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
                <Button variant="premium" size="xl" className="group">
                  Apply for Access
                  <ArrowRight className="w-5 h-5 group-hover:translate-x-1 transition-transform" />
                </Button>
                <p className="text-sm text-muted-foreground">Limited onboardings per month</p>
              </div>
            </div>
          </div>
        </motion.div>
      </div>
    </section>
  );
};

export default Pricing;
