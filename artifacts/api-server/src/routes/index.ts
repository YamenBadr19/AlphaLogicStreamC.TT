import { Router, type IRouter } from "express";
import healthRouter from "./health";
import botRouter from "./bot";
import positionsRouter from "./positions";
import signalsRouter from "./signals";
import marketRouter from "./market";

const router: IRouter = Router();

router.use(healthRouter);
router.use(botRouter);
router.use(positionsRouter);
router.use(signalsRouter);
router.use(marketRouter);

export default router;
