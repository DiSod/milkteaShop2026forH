/* ============================================================
 * 脚本：00-prediction-schema.sql
 * 用途：第 16—18 周「预测」相关对象（主库 milktea_shop）
 *       prediction_run        每次预测任务的运行记录（一运行一行）
 *       prediction_model      按商品一条线性回归的系数与测试集指标
 *       prediction_result     预测结果：商品 × 日期（测试集评估 + 次日预测）
 *       prediction_replenish  原料级建议补货量
 * 幂等：是 —— 不存在才建；**不删已有运行记录**（再次运行新增 run_id，不覆盖）
 * 说明：这四张表不以 tbl_ 开头，不属于 18 张业务表（回归 TC-01 只数 tbl[_]% 表），
 *       是第四阶段新增的预测对象；已接入 99-rebuild.sql（第 16—17 周），train_predict.py 仍会幂等补建。
 * 依赖：01-schema（tbl_product / tbl_ingredient / tbl_spec_option / tbl_recipe）
 * ============================================================ */

SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ------------------------------------------------------------
 * 1. prediction_run —— 运行记录
 *    成功与失败都留一行；status 只有 SUCCESS / FAILED 两种。
 * ------------------------------------------------------------ */
IF OBJECT_ID(N'dbo.prediction_run', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.prediction_run (
        run_id            INT IDENTITY(1, 1) NOT NULL,
        run_time          DATETIME2(0)      NOT NULL
                          CONSTRAINT df_prediction_run_time DEFAULT SYSDATETIME(),
        predict_date      DATE              NOT NULL,   -- 预测目标日（T+1）
        train_start_date  DATE              NOT NULL,
        train_end_date    DATE              NOT NULL,
        test_start_date   DATE              NOT NULL,
        test_end_date     DATE              NOT NULL,
        data_version      NVARCHAR(200)     NOT NULL,   -- 数据来源 + 区间 + 行数 + 指纹
        model_name        NVARCHAR(80)      NOT NULL,
        feature_list      NVARCHAR(300)     NOT NULL,
        safety_stock_note NVARCHAR(200)     NULL,
        status            VARCHAR(10)       NOT NULL,
        message           NVARCHAR(400)     NULL,       -- 失败原因 / 成功摘要
        train_rows        INT               NULL,
        test_rows         INT               NULL,
        mae_test          DECIMAL(12, 4)    NULL,
        rmse_test         DECIMAL(12, 4)    NULL,
        wape_test         DECIMAL(12, 4)    NULL,       -- Σ|误差| / Σ实际销量
        baseline_wape     DECIMAL(12, 4)    NULL,       -- 朴素基线（用前一日销量）的 WAPE
        CONSTRAINT pk_prediction_run PRIMARY KEY (run_id),
        CONSTRAINT ck_prediction_run_status CHECK (status IN ('SUCCESS', 'FAILED')),
        CONSTRAINT ck_prediction_run_dates CHECK (
            train_start_date <= train_end_date
            AND train_end_date <= test_start_date
            AND test_start_date <= test_end_date
            AND predict_date > test_end_date
        )
    );
END
GO

/* ------------------------------------------------------------
 * 2. prediction_model —— 每个商品一条简单线性回归
 *    特征顺序固定：lag_1, lag_7, rolling_7_mean, is_weekend, is_holiday, weekday_no
 * ------------------------------------------------------------ */
IF OBJECT_ID(N'dbo.prediction_model', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.prediction_model (
        run_id              INT            NOT NULL,
        product_id          INT            NOT NULL,
        intercept           DECIMAL(18, 6) NOT NULL,
        coef_lag_1          DECIMAL(18, 6) NOT NULL,
        coef_lag_7          DECIMAL(18, 6) NOT NULL,
        coef_rolling_7_mean DECIMAL(18, 6) NOT NULL,
        coef_is_weekend     DECIMAL(18, 6) NOT NULL,
        coef_is_holiday     DECIMAL(18, 6) NOT NULL,
        coef_weekday_no     DECIMAL(18, 6) NOT NULL,
        train_rows          INT            NOT NULL,
        test_rows           INT            NOT NULL,
        mae_test            DECIMAL(12, 4) NULL,
        wape_test           DECIMAL(12, 4) NULL,
        CONSTRAINT pk_prediction_model PRIMARY KEY (run_id, product_id),
        CONSTRAINT fk_prediction_model_run FOREIGN KEY (run_id)
            REFERENCES dbo.prediction_run (run_id),
        CONSTRAINT fk_prediction_model_product FOREIGN KEY (product_id)
            REFERENCES dbo.tbl_product (product_id)
    );
END
GO

/* ------------------------------------------------------------
 * 3. prediction_result —— 预测结果（商品 × 日期）
 *    result_scope = 'TEST'      ：时间划分出的测试集，逐日预测 vs 实际
 *    result_scope = 'FORECAST'  ：最新的次日预测（每个商品一行）
 *    predicted_qty_raw 是模型原始输出（可能为负）；predicted_qty 已截断到 ≥0；
 *    predicted_qty_ceil 是补货计算使用的向上取整整数杯数。
 * ------------------------------------------------------------ */
IF OBJECT_ID(N'dbo.prediction_result', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.prediction_result (
        run_id             INT            NOT NULL,
        result_scope       VARCHAR(10)    NOT NULL,
        product_id         INT            NOT NULL,
        predict_date       DATE           NOT NULL,
        predicted_qty_raw  DECIMAL(12, 4) NOT NULL,
        predicted_qty      DECIMAL(12, 4) NOT NULL,
        predicted_qty_ceil INT            NOT NULL,
        actual_qty         INT            NULL,   -- 仅 TEST 行有值
        error_qty          DECIMAL(12, 4) NULL,   -- 仅 TEST 行：predicted_qty − actual_qty
        CONSTRAINT pk_prediction_result PRIMARY KEY (run_id, result_scope, product_id, predict_date),
        CONSTRAINT fk_prediction_result_run FOREIGN KEY (run_id)
            REFERENCES dbo.prediction_run (run_id),
        CONSTRAINT fk_prediction_result_product FOREIGN KEY (product_id)
            REFERENCES dbo.tbl_product (product_id),
        CONSTRAINT ck_prediction_result_scope CHECK (result_scope IN ('TEST', 'FORECAST')),
        CONSTRAINT ck_prediction_result_nonneg CHECK (
            predicted_qty >= 0 AND predicted_qty_ceil >= 0
        ),
        CONSTRAINT ck_prediction_result_actual CHECK (
            (result_scope = 'TEST' AND actual_qty IS NOT NULL AND error_qty IS NOT NULL)
            OR (result_scope = 'FORECAST' AND actual_qty IS NULL AND error_qty IS NULL)
        )
    );
END
GO

/* ------------------------------------------------------------
 * 4. prediction_replenish —— 原料级建议补货量（第 17 周：目标库存法）
 *    预测杯数 × 标准配方单耗（中杯 M + 五分糖 S50）= 预测耗用量；
 *    安全库存 = 测试期 90 天「模型低估缺口」的 95% 经验分位（服务水平 95%）；
 *    提前期 = 历史库已到货采购单「下单→到货」平均间隔向上取整（限 1~30 天，无历史默认 2 天）；
 *    在途量 = 主库未收货采购余量（ORDERED / ARRIVED / PARTIAL 且 qty_ordered > qty_received）；
 *    起订量 = 包装规格换算到原料单位的量（如 500g/袋 → 500 g；无法解析时按 1 计）；
 *    目标库存 = 预测耗用量 × (提前期 + 1) + 安全库存；
 *    建议补货量 = 缺口为正时按起订量向上取整：ceil((目标库存 − 当前库存 − 在途量) / 起订量) × 起订量。
 * ------------------------------------------------------------ */
IF OBJECT_ID(N'dbo.prediction_replenish', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.prediction_replenish (
        run_id          INT            NOT NULL,
        ingredient_id   INT            NOT NULL,
        predicted_usage DECIMAL(12, 3) NOT NULL,   -- 预测次日耗用量
        safety_stock    DECIMAL(12, 3) NOT NULL,   -- 安全库存（测试期缺口 95% 分位）
        current_stock   DECIMAL(12, 3) NOT NULL,   -- 当前库存（主库 tbl_ingredient.qty_on_hand）
        suggested_qty   DECIMAL(12, 3) NOT NULL,   -- 建议补货量（≥0，起订量整数倍）
        lead_time_days  INT            NOT NULL,   -- 提前期（天，1~30）
        on_order_stock  DECIMAL(12, 3) NOT NULL,   -- 在途量（未收货采购余量）
        moq             DECIMAL(12, 3) NOT NULL,   -- 起订量（包装规格换算到原料单位）
        target_stock    DECIMAL(12, 3) NOT NULL,   -- 目标库存 = 耗用 × (提前期 + 1) + 安全库存
        CONSTRAINT pk_prediction_replenish PRIMARY KEY (run_id, ingredient_id),
        CONSTRAINT fk_prediction_replenish_run FOREIGN KEY (run_id)
            REFERENCES dbo.prediction_run (run_id),
        CONSTRAINT fk_prediction_replenish_ingredient FOREIGN KEY (ingredient_id)
            REFERENCES dbo.tbl_ingredient (ingredient_id),
        CONSTRAINT ck_prediction_replenish_nonneg CHECK (
            predicted_usage >= 0 AND safety_stock >= 0 AND current_stock >= 0
            AND suggested_qty >= 0
        ),
        CONSTRAINT ck_prediction_replenish_plan CHECK (
            lead_time_days BETWEEN 1 AND 30 AND on_order_stock >= 0
            AND moq > 0 AND target_stock >= 0
        )
    );
END
GO

/* 已有库（旧版 6 列）：幂等补齐第 17 周新增的 4 列与约束 */
IF COL_LENGTH(N'dbo.prediction_replenish', N'lead_time_days') IS NULL
    ALTER TABLE dbo.prediction_replenish ADD lead_time_days INT NOT NULL
        CONSTRAINT df_prediction_replenish_lead DEFAULT (2);
IF COL_LENGTH(N'dbo.prediction_replenish', N'on_order_stock') IS NULL
    ALTER TABLE dbo.prediction_replenish ADD on_order_stock DECIMAL(12, 3) NOT NULL
        CONSTRAINT df_prediction_replenish_on_order DEFAULT (0);
IF COL_LENGTH(N'dbo.prediction_replenish', N'moq') IS NULL
    ALTER TABLE dbo.prediction_replenish ADD moq DECIMAL(12, 3) NOT NULL
        CONSTRAINT df_prediction_replenish_moq DEFAULT (1);
IF COL_LENGTH(N'dbo.prediction_replenish', N'target_stock') IS NULL
    ALTER TABLE dbo.prediction_replenish ADD target_stock DECIMAL(12, 3) NOT NULL
        CONSTRAINT df_prediction_replenish_target DEFAULT (0);
GO

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints
               WHERE name = N'ck_prediction_replenish_plan'
                 AND parent_object_id = OBJECT_ID(N'dbo.prediction_replenish'))
    ALTER TABLE dbo.prediction_replenish ADD CONSTRAINT ck_prediction_replenish_plan CHECK (
        lead_time_days BETWEEN 1 AND 30 AND on_order_stock >= 0
        AND moq > 0 AND target_stock >= 0
    );
GO

PRINT N'【预测对象】prediction_run / prediction_model / prediction_result / prediction_replenish 已就绪（幂等，不删历史运行记录）。';
GO
