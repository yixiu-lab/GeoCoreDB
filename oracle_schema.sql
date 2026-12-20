-- 实验二：AI 产品企业—客户—订单空间管理系统（Oracle 11g）
-- 在个人实验 schema 中运行。S2_ 前缀避免覆盖实验一的 OPC_COMPANY、AI_PRODUCT、AI_ORDER。

CREATE TABLE S2_SERVICE_AREA (
    area_id       NUMBER(8)       CONSTRAINT PK_S2_SERVICE_AREA PRIMARY KEY,
    area_name     VARCHAR2(80)    NOT NULL,
    area_level    VARCHAR2(20)    NOT NULL,
    geom          MDSYS.SDO_GEOMETRY NOT NULL,
    CONSTRAINT CK_S2_AREA_LEVEL CHECK (area_level IN ('城区', '郊区', '全域'))
);

CREATE TABLE S2_OPC_COMPANY (
    company_id    NUMBER(8)       CONSTRAINT PK_S2_OPC_COMPANY PRIMARY KEY,
    company_name  VARCHAR2(100)   NOT NULL,
    ai_direction  VARCHAR2(100),
    area_id       NUMBER(8)       NOT NULL,
    geom          MDSYS.SDO_GEOMETRY NOT NULL,
    CONSTRAINT FK_S2_COMPANY_AREA FOREIGN KEY (area_id)
        REFERENCES S2_SERVICE_AREA(area_id)
);

CREATE TABLE S2_AI_PRODUCT (
    product_id    NUMBER(8)       CONSTRAINT PK_S2_AI_PRODUCT PRIMARY KEY,
    company_id    NUMBER(8)       NOT NULL,
    product_name  VARCHAR2(100)   NOT NULL,
    price         NUMBER(10,2)    NOT NULL,
    CONSTRAINT CK_S2_PRODUCT_PRICE CHECK (price >= 0),
    CONSTRAINT FK_S2_PRODUCT_COMPANY FOREIGN KEY (company_id)
        REFERENCES S2_OPC_COMPANY(company_id)
);

-- 产品与服务片区为多对多：一个产品可在多个片区提供，一个片区也可提供多个产品。
CREATE TABLE S2_PRODUCT_AREA (
    product_id        NUMBER(8)      NOT NULL,
    area_id           NUMBER(8)      NOT NULL,
    available_from    DATE,
    CONSTRAINT PK_S2_PRODUCT_AREA PRIMARY KEY (product_id, area_id),
    CONSTRAINT FK_S2_PA_PRODUCT FOREIGN KEY (product_id)
        REFERENCES S2_AI_PRODUCT(product_id),
    CONSTRAINT FK_S2_PA_AREA FOREIGN KEY (area_id)
        REFERENCES S2_SERVICE_AREA(area_id)
);

CREATE TABLE S2_CUSTOMER (
    customer_id    NUMBER(8)      CONSTRAINT PK_S2_CUSTOMER PRIMARY KEY,
    customer_name  VARCHAR2(100)  NOT NULL,
    phone          VARCHAR2(30),
    area_id        NUMBER(8)      NOT NULL,
    geom           MDSYS.SDO_GEOMETRY NOT NULL,
    CONSTRAINT FK_S2_CUSTOMER_AREA FOREIGN KEY (area_id)
        REFERENCES S2_SERVICE_AREA(area_id)
);

CREATE TABLE S2_AI_ORDER (
    order_id      NUMBER(8)       CONSTRAINT PK_S2_AI_ORDER PRIMARY KEY,
    product_id    NUMBER(8)       NOT NULL,
    customer_id   NUMBER(8)       NOT NULL,
    amount        NUMBER(10,2)    NOT NULL,
    order_date    DATE            NOT NULL,
    CONSTRAINT CK_S2_ORDER_AMOUNT CHECK (amount >= 0),
    CONSTRAINT FK_S2_ORDER_PRODUCT FOREIGN KEY (product_id)
        REFERENCES S2_AI_PRODUCT(product_id),
    CONSTRAINT FK_S2_ORDER_CUSTOMER FOREIGN KEY (customer_id)
        REFERENCES S2_CUSTOMER(customer_id)
);

-- 订单与回执为一对一：order_id 同时作为主键和外键。
CREATE TABLE S2_ORDER_RECEIPT (
    order_id       NUMBER(8)      CONSTRAINT PK_S2_ORDER_RECEIPT PRIMARY KEY,
    receipt_code   VARCHAR2(40)   NOT NULL UNIQUE,
    issued_date    DATE           NOT NULL,
    receipt_status VARCHAR2(20)   NOT NULL,
    CONSTRAINT CK_S2_RECEIPT_STATUS CHECK (receipt_status IN ('已开具', '待开具', '已作废')),
    CONSTRAINT FK_S2_RECEIPT_ORDER FOREIGN KEY (order_id)
        REFERENCES S2_AI_ORDER(order_id)
);

-- Oracle Spatial 空间元数据：经纬度采用 WGS 84 / SRID 4326。
INSERT INTO USER_SDO_GEOM_METADATA (TABLE_NAME, COLUMN_NAME, DIMINFO, SRID)
VALUES ('S2_SERVICE_AREA', 'GEOM',
        MDSYS.SDO_DIM_ARRAY(
            MDSYS.SDO_DIM_ELEMENT('LONGITUDE', 73, 135, 0.0005),
            MDSYS.SDO_DIM_ELEMENT('LATITUDE', 3, 54, 0.0005)), 4326);

INSERT INTO USER_SDO_GEOM_METADATA (TABLE_NAME, COLUMN_NAME, DIMINFO, SRID)
VALUES ('S2_OPC_COMPANY', 'GEOM',
        MDSYS.SDO_DIM_ARRAY(
            MDSYS.SDO_DIM_ELEMENT('LONGITUDE', 73, 135, 0.0005),
            MDSYS.SDO_DIM_ELEMENT('LATITUDE', 3, 54, 0.0005)), 4326);

INSERT INTO USER_SDO_GEOM_METADATA (TABLE_NAME, COLUMN_NAME, DIMINFO, SRID)
VALUES ('S2_CUSTOMER', 'GEOM',
        MDSYS.SDO_DIM_ARRAY(
            MDSYS.SDO_DIM_ELEMENT('LONGITUDE', 73, 135, 0.0005),
            MDSYS.SDO_DIM_ELEMENT('LATITUDE', 3, 54, 0.0005)), 4326);

CREATE INDEX S2_SERVICE_AREA_SIDX ON S2_SERVICE_AREA(GEOM)
    INDEXTYPE IS MDSYS.SPATIAL_INDEX;
CREATE INDEX S2_COMPANY_SIDX ON S2_OPC_COMPANY(GEOM)
    INDEXTYPE IS MDSYS.SPATIAL_INDEX;
CREATE INDEX S2_CUSTOMER_SIDX ON S2_CUSTOMER(GEOM)
    INDEXTYPE IS MDSYS.SPATIAL_INDEX;

CREATE INDEX IX_S2_COMPANY_AREA ON S2_OPC_COMPANY(AREA_ID);
CREATE INDEX IX_S2_PRODUCT_COMPANY ON S2_AI_PRODUCT(COMPANY_ID);
CREATE INDEX IX_S2_CUSTOMER_AREA ON S2_CUSTOMER(AREA_ID);
CREATE INDEX IX_S2_ORDER_PRODUCT ON S2_AI_ORDER(PRODUCT_ID);
CREATE INDEX IX_S2_ORDER_CUSTOMER ON S2_AI_ORDER(CUSTOMER_ID);

CREATE OR REPLACE VIEW S2_ORDER_DETAIL_V AS
SELECT o.order_id, o.order_date, o.amount,
       p.product_id, p.product_name,
       c.company_id, c.company_name,
       u.customer_id, u.customer_name,
       a.area_id, a.area_name
FROM S2_AI_ORDER o
JOIN S2_AI_PRODUCT p ON p.product_id = o.product_id
JOIN S2_OPC_COMPANY c ON c.company_id = p.company_id
JOIN S2_CUSTOMER u ON u.customer_id = o.customer_id
JOIN S2_SERVICE_AREA a ON a.area_id = u.area_id;

COMMIT;

-- 演示数据（坐标为示例值；正式实验请换成本人采集或选定的点位）。
INSERT INTO S2_SERVICE_AREA (area_id, area_name, area_level, geom)
VALUES (1, '武汉示例服务片区', '城区',
        MDSYS.SDO_GEOMETRY(2003, 4326, NULL,
            MDSYS.SDO_ELEM_INFO_ARRAY(1, 1003, 1),
            MDSYS.SDO_ORDINATE_ARRAY(
                113.50, 29.90, 115.00, 29.90, 115.00, 31.00,
                113.50, 31.00, 113.50, 29.90)));

INSERT INTO S2_OPC_COMPANY (company_id, company_name, ai_direction, area_id, geom)
VALUES (1, '时空智能工作室', '空间数据库运维', 1,
        MDSYS.SDO_GEOMETRY(2001, 4326,
            MDSYS.SDO_POINT_TYPE(114.36, 30.52, NULL), NULL, NULL));

INSERT INTO S2_AI_PRODUCT (product_id, company_id, product_name, price)
VALUES (1, 1, '空间数据管理平台', 499.00);

INSERT INTO S2_PRODUCT_AREA (product_id, area_id, available_from)
VALUES (1, 1, DATE '2026-01-01');

INSERT INTO S2_CUSTOMER (customer_id, customer_name, phone, area_id, geom)
VALUES (1, '示例客户甲', NULL, 1,
        MDSYS.SDO_GEOMETRY(2001, 4326,
            MDSYS.SDO_POINT_TYPE(114.30, 30.55, NULL), NULL, NULL));

INSERT INTO S2_AI_ORDER (order_id, product_id, customer_id, amount, order_date)
VALUES (1, 1, 1, 499.00, DATE '2026-11-30');

INSERT INTO S2_ORDER_RECEIPT (order_id, receipt_code, issued_date, receipt_status)
VALUES (1, 'DEMO-RCPT-0001', DATE '2026-11-30', '已开具');

COMMIT;

-- 点落在指定服务片区内的公司和客户（精确空间关系判断）。
SELECT 'COMPANY' AS entity_type, c.company_id AS entity_id,
       c.company_name AS entity_name, a.area_name
FROM S2_OPC_COMPANY c
JOIN S2_SERVICE_AREA a ON a.area_id = c.area_id
WHERE SDO_RELATE(c.geom, a.geom, 'mask=INSIDE+COVEREDBY') = 'TRUE'
UNION ALL
SELECT 'CUSTOMER', u.customer_id, u.customer_name, a.area_name
FROM S2_CUSTOMER u
JOIN S2_SERVICE_AREA a ON a.area_id = u.area_id
WHERE SDO_RELATE(u.geom, a.geom, 'mask=INSIDE+COVEREDBY') = 'TRUE';

-- 延续实验一的三表业务查询：公司、产品、订单。
SELECT c.company_name, p.product_name, o.amount, o.order_date
FROM S2_OPC_COMPANY c
JOIN S2_AI_PRODUCT p ON p.company_id = c.company_id
JOIN S2_AI_ORDER o ON o.product_id = p.product_id
ORDER BY o.order_date DESC;

-- 按片区汇总订单金额（视图查询）。
SELECT area_name, COUNT(*) AS order_count, SUM(amount) AS total_amount
FROM S2_ORDER_DETAIL_V
GROUP BY area_name
ORDER BY total_amount DESC;
