import { motion } from "framer-motion";
import { Brain, Layout, Server, CreditCard, Check } from "lucide-react";

const deliverables = [
  {
    icon: Layout,
    title: "AI Co‑Founder Workspace",
    description: "A Next.js app where you enter goals and receive business plans, offers, funnels, and tasks.",
  },
  {
    icon: Brain,
    title: "Multi‑Agent Brain",
    description: "5 specialized agents (Research, Strategy, Product, Marketing, Analytics) working together to validate ideas, design offers, and generate assets.",
  },
  {
    icon: Server,
    title: "Backend & Infra",
    description: "A FastAPI backend with PostgreSQL, Redis, Docker/Terraform deployment, monitoring, and authentication baked in.",
  },
  {
    icon: CreditCard,
    title: "Revenue Engine",
    description: "Stripe subscriptions and usage billing wired into your system with MRR, churn, and LTV tracking.",
  },
];

const WhatYouGet = () => {
  return (
    <section id="features" className="py-24 relative overflow-hidden">
      {/* Background accent */}
      <div className="absolute top-1/2 right-0 w-[600px] h-[600px] bg-secondary/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2" />
      
      <div className="container px-4 relative z-10">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6 }}
          className="text-center mb-16"
        >
          <p className="text-primary font-medium mb-4">What You Get</p>
          <h2 className="text-3xl md:text-4xl font-bold mb-4">
            A complete, <span className="text-gradient-primary">production‑ready system</span>
          </h2>
          <p className="text-lg text-muted-foreground max-w-2xl mx-auto">
            Not a course. Not a prompt pack. A full business operating system installed under your GitHub, your domain, and your cloud.
          </p>
        </motion.div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 max-w-5xl mx-auto mb-12">
          {deliverables.map((item, i) => (
            <motion.div
              key={i}
              initial={{ opacity: 0, y: 30 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: i * 0.1 }}
              className="p-8 rounded-2xl bg-card border border-border hover:border-glow transition-all duration-300"
            >
              <div className="flex items-start gap-5">
                <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-primary/20 to-primary/5 flex items-center justify-center shrink-0">
                  <item.icon className="w-6 h-6 text-primary" />
                </div>
                <div>
                  <h3 className="text-xl font-semibold mb-2">{item.title}</h3>
                  <p className="text-muted-foreground">{item.description}</p>
                </div>
              </div>
            </motion.div>
          ))}
        </div>

        {/* Ownership callout */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          transition={{ duration: 0.6, delay: 0.4 }}
          className="max-w-3xl mx-auto p-6 rounded-2xl bg-gradient-to-r from-secondary/10 to-secondary/5 border border-secondary/20"
        >
          <div className="flex items-center gap-3 mb-3">
            <Check className="w-5 h-5 text-secondary" />
            <p className="font-semibold text-lg">Everything is installed under your GitHub, your domain, and your cloud.</p>
          </div>
          <p className="text-muted-foreground pl-8">
            This is a done‑for‑you build, not self‑serve software.
          </p>
        </motion.div>
      </div>
    </section>
  );
};

export default WhatYouGet;
