import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// Payslips page: amounts count up, the payslip tilts with the pointer.
// Everything is already correct in the page; this only animates it.
const inr = (n) => "₹" + Math.round(n).toLocaleString("en-IN");

export class PortalPayslips extends Interaction {
    static selector = ".o_ft_pay";

    start() {
        if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
            return;
        }
        for (const holder of this.el.querySelectorAll("[data-ft-count]")) {
            this.countUp(holder.querySelector(".o_ft_num") || holder, Number(holder.dataset.ftCount) || 0);
        }
        const slip = this.el.querySelector(".o_ft_pay_tilt");
        if (slip && window.matchMedia("(hover: hover)").matches) {
            this.addListener(slip, "pointermove", (ev) => {
                const r = slip.getBoundingClientRect();
                const x = (ev.clientX - r.left) / r.width - 0.5;
                const y = (ev.clientY - r.top) / r.height - 0.5;
                slip.style.transform = `rotateY(${x * 8}deg) rotateX(${-y * 8}deg)`;
            });
            this.addListener(slip, "pointerleave", () => {
                slip.style.transform = "";
            });
        }
    }

    countUp(el, target) {
        const duration = 1100;
        const begin = performance.now();
        const step = (now) => {
            const t = Math.min(1, (now - begin) / duration);
            el.textContent = inr(target * (1 - Math.pow(1 - t, 3)));
            if (t < 1) {
                this.waitForAnimationFrame(() => step(performance.now()));
            } else {
                el.textContent = inr(target);
            }
        };
        el.textContent = inr(0);
        this.waitForAnimationFrame(() => step(performance.now()));
    }
}

registry.category("public.interactions").add("ft_portal_payslips.payslips", PortalPayslips);
