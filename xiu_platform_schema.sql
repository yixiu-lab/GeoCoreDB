-- 一休 Agent 业务平台增量表（Oracle 11g）
-- 本脚本只新增 XIU_ 前缀对象，不修改空间实验 S2_ 表。
-- 在目标 schema 中仅执行一次；前端通过 XIU_GLOBAL_ID_SEQ 生成平台记录编号。

CREATE SEQUENCE XIU_GLOBAL_ID_SEQ START WITH 1000 INCREMENT BY 1 NOCACHE NOCYCLE;

CREATE TABLE XIU_USER_ACCOUNT (
    user_id         NUMBER(10)       CONSTRAINT XIU_USER_ACCOUNT_PK PRIMARY KEY,
    account_name    VARCHAR2(80 CHAR) NOT NULL,
    display_name    VARCHAR2(100 CHAR) NOT NULL,
    email           VARCHAR2(200 CHAR),
    phone           VARCHAR2(30 CHAR),
    account_status  VARCHAR2(20 CHAR) DEFAULT '正常' NOT NULL,
    created_at      DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_USER_ACCOUNT_NAME_UQ UNIQUE (account_name),
    CONSTRAINT XIU_USER_ACCOUNT_EMAIL_UQ UNIQUE (email),
    CONSTRAINT XIU_USER_ACCOUNT_STATUS_CK CHECK (account_status IN ('正常', '停用'))
);

CREATE TABLE XIU_COMPANY (
    company_id      NUMBER(10)       CONSTRAINT XIU_COMPANY_PK PRIMARY KEY,
    company_name    VARCHAR2(160 CHAR) NOT NULL,
    industry        VARCHAR2(80 CHAR),
    company_size    VARCHAR2(30 CHAR),
    company_status  VARCHAR2(20 CHAR) DEFAULT '正常' NOT NULL,
    created_at      DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_COMPANY_STATUS_CK CHECK (company_status IN ('正常', '停用'))
);

CREATE TABLE XIU_COMPANY_MEMBER (
    membership_id   NUMBER(10)       CONSTRAINT XIU_COMPANY_MEMBER_PK PRIMARY KEY,
    company_id      NUMBER(10)       NOT NULL,
    user_id         NUMBER(10)       NOT NULL,
    member_role     VARCHAR2(30 CHAR) DEFAULT '成员' NOT NULL,
    created_at      DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_MEMBER_COMPANY_FK FOREIGN KEY (company_id) REFERENCES XIU_COMPANY(company_id),
    CONSTRAINT XIU_MEMBER_USER_FK FOREIGN KEY (user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_MEMBER_PAIR_UQ UNIQUE (company_id, user_id),
    CONSTRAINT XIU_MEMBER_ROLE_CK CHECK (member_role IN ('负责人', '管理员', '成员'))
);

CREATE TABLE XIU_BUSINESS_MODEL (
    model_id          NUMBER(10)       CONSTRAINT XIU_BUSINESS_MODEL_PK PRIMARY KEY,
    owner_user_id     NUMBER(10)       NOT NULL,
    company_id        NUMBER(10),
    model_name        VARCHAR2(160 CHAR) NOT NULL,
    version_no        NUMBER(6)        DEFAULT 1 NOT NULL,
    process_summary   VARCHAR2(1000 CHAR) NOT NULL,
    tools_summary     VARCHAR2(1000 CHAR),
    data_sources      VARCHAR2(1000 CHAR),
    pain_points       VARCHAR2(1000 CHAR),
    desired_outcome   VARCHAR2(1000 CHAR),
    model_status      VARCHAR2(20 CHAR) DEFAULT '草稿' NOT NULL,
    created_at        DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_MODEL_OWNER_FK FOREIGN KEY (owner_user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_MODEL_COMPANY_FK FOREIGN KEY (company_id) REFERENCES XIU_COMPANY(company_id),
    CONSTRAINT XIU_MODEL_VERSION_CK CHECK (version_no > 0),
    CONSTRAINT XIU_MODEL_STATUS_CK CHECK (model_status IN ('草稿', '已确认', '已归档'))
);

CREATE TABLE XIU_REQUIREMENT (
    requirement_id     NUMBER(10)       CONSTRAINT XIU_REQUIREMENT_PK PRIMARY KEY,
    model_id           NUMBER(10)       NOT NULL,
    submitter_user_id  NUMBER(10)       NOT NULL,
    title              VARCHAR2(160 CHAR) NOT NULL,
    problem_summary    VARCHAR2(1000 CHAR) NOT NULL,
    desired_result     VARCHAR2(1000 CHAR) NOT NULL,
    input_summary      VARCHAR2(1000 CHAR),
    budget_min         NUMBER(12,2),
    budget_max         NUMBER(12,2),
    deadline_date      DATE,
    priority           VARCHAR2(12 CHAR) DEFAULT '普通' NOT NULL,
    requirement_status VARCHAR2(20 CHAR) DEFAULT '待评估' NOT NULL,
    created_at         DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_REQUIREMENT_MODEL_FK FOREIGN KEY (model_id) REFERENCES XIU_BUSINESS_MODEL(model_id),
    CONSTRAINT XIU_REQUIREMENT_USER_FK FOREIGN KEY (submitter_user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_REQUIREMENT_MIN_CK CHECK (budget_min IS NULL OR budget_min >= 0),
    CONSTRAINT XIU_REQUIREMENT_MAX_CK CHECK (budget_max IS NULL OR budget_max >= 0),
    CONSTRAINT XIU_REQUIREMENT_RANGE_CK CHECK (budget_min IS NULL OR budget_max IS NULL OR budget_min <= budget_max),
    CONSTRAINT XIU_REQUIREMENT_PRIORITY_CK CHECK (priority IN ('低', '普通', '高')),
    CONSTRAINT XIU_REQUIREMENT_STATUS_CK CHECK (requirement_status IN ('待评估', '已确认', '开发中', '已完成', '已取消'))
);

CREATE TABLE XIU_DEVELOPER_PROFILE (
    developer_id       NUMBER(10)       CONSTRAINT XIU_DEVELOPER_PROFILE_PK PRIMARY KEY,
    user_id            NUMBER(10)       NOT NULL,
    specialty_summary  VARCHAR2(1000 CHAR) NOT NULL,
    profile_summary    VARCHAR2(1000 CHAR),
    verification_status VARCHAR2(20 CHAR) DEFAULT '待认证' NOT NULL,
    availability_status VARCHAR2(20 CHAR) DEFAULT '可接单' NOT NULL,
    created_at         DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_DEVELOPER_USER_FK FOREIGN KEY (user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_DEVELOPER_USER_UQ UNIQUE (user_id),
    CONSTRAINT XIU_DEVELOPER_VERIFY_CK CHECK (verification_status IN ('待认证', '已认证', '未通过')),
    CONSTRAINT XIU_DEVELOPER_AVAIL_CK CHECK (availability_status IN ('可接单', '暂不接单'))
);

CREATE TABLE XIU_PROJECT (
    project_id       NUMBER(10)       CONSTRAINT XIU_PROJECT_PK PRIMARY KEY,
    requirement_id   NUMBER(10)       NOT NULL,
    developer_id     NUMBER(10)       NOT NULL,
    project_name     VARCHAR2(160 CHAR) NOT NULL,
    project_status   VARCHAR2(20 CHAR) DEFAULT '待开始' NOT NULL,
    agreed_amount    NUMBER(12,2),
    hosting_status   VARCHAR2(20 CHAR) DEFAULT '未托管' NOT NULL,
    hosting_frequency VARCHAR2(40 CHAR),
    hosting_start    DATE,
    hosting_end      DATE,
    created_at       DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_PROJECT_REQ_FK FOREIGN KEY (requirement_id) REFERENCES XIU_REQUIREMENT(requirement_id),
    CONSTRAINT XIU_PROJECT_DEV_FK FOREIGN KEY (developer_id) REFERENCES XIU_DEVELOPER_PROFILE(developer_id),
    CONSTRAINT XIU_PROJECT_REQ_UQ UNIQUE (requirement_id),
    CONSTRAINT XIU_PROJECT_AMOUNT_CK CHECK (agreed_amount IS NULL OR agreed_amount >= 0),
    CONSTRAINT XIU_PROJECT_STATUS_CK CHECK (project_status IN ('待开始', '进行中', '待验收', '已完成', '已取消')),
    CONSTRAINT XIU_PROJECT_HOST_CK CHECK (hosting_status IN ('未托管', '待启用', '运行中', '暂停', '已结束'))
);

CREATE TABLE XIU_DELIVERABLE (
    deliverable_id    NUMBER(10)       CONSTRAINT XIU_DELIVERABLE_PK PRIMARY KEY,
    project_id        NUMBER(10)       NOT NULL,
    title             VARCHAR2(160 CHAR) NOT NULL,
    description       VARCHAR2(1000 CHAR),
    artifact_uri      VARCHAR2(1000 CHAR),
    deliverable_status VARCHAR2(20 CHAR) DEFAULT '已提交' NOT NULL,
    created_at        DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_DELIVERABLE_PROJECT_FK FOREIGN KEY (project_id) REFERENCES XIU_PROJECT(project_id),
    CONSTRAINT XIU_DELIVERABLE_STATUS_CK CHECK (deliverable_status IN ('草稿', '已提交', '已接受', '需修改'))
);

CREATE TABLE XIU_EXECUTION_RECORD (
    execution_id      NUMBER(10)       CONSTRAINT XIU_EXECUTION_RECORD_PK PRIMARY KEY,
    project_id        NUMBER(10)       NOT NULL,
    run_date          DATE DEFAULT SYSDATE NOT NULL,
    run_status        VARCHAR2(20 CHAR) DEFAULT '成功' NOT NULL,
    result_summary    VARCHAR2(1000 CHAR),
    exception_summary VARCHAR2(1000 CHAR),
    created_at        DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_EXECUTION_PROJECT_FK FOREIGN KEY (project_id) REFERENCES XIU_PROJECT(project_id),
    CONSTRAINT XIU_EXECUTION_STATUS_CK CHECK (run_status IN ('待执行', '运行中', '成功', '失败', '已暂停'))
);

CREATE TABLE XIU_VALIDATION_RECORD (
    validation_id     NUMBER(10)       CONSTRAINT XIU_VALIDATION_RECORD_PK PRIMARY KEY,
    deliverable_id    NUMBER(10)       NOT NULL,
    reviewer_user_id  NUMBER(10)       NOT NULL,
    validation_result VARCHAR2(20 CHAR) NOT NULL,
    review_method     VARCHAR2(40 CHAR) DEFAULT '人工复核' NOT NULL,
    review_note       VARCHAR2(1000 CHAR),
    reviewed_at       DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_VALIDATION_DELIVERY_FK FOREIGN KEY (deliverable_id) REFERENCES XIU_DELIVERABLE(deliverable_id),
    CONSTRAINT XIU_VALIDATION_USER_FK FOREIGN KEY (reviewer_user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_VALIDATION_RESULT_CK CHECK (validation_result IN ('通过', '需修改', '不通过'))
);

CREATE TABLE XIU_COMMUNITY_POST (
    post_id         NUMBER(10)       CONSTRAINT XIU_COMMUNITY_POST_PK PRIMARY KEY,
    author_user_id  NUMBER(10)       NOT NULL,
    post_type       VARCHAR2(20 CHAR) NOT NULL,
    title           VARCHAR2(160 CHAR) NOT NULL,
    post_body       VARCHAR2(1000 CHAR) NOT NULL,
    post_status     VARCHAR2(20 CHAR) DEFAULT '草稿' NOT NULL,
    created_at      DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_POST_AUTHOR_FK FOREIGN KEY (author_user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_POST_TYPE_CK CHECK (post_type IN ('案例', '问题', '文章', '模板分享')),
    CONSTRAINT XIU_POST_STATUS_CK CHECK (post_status IN ('草稿', '已发布', '已隐藏'))
);

CREATE TABLE XIU_POST_COMMENT (
    comment_id        NUMBER(10)       CONSTRAINT XIU_POST_COMMENT_PK PRIMARY KEY,
    post_id           NUMBER(10)       NOT NULL,
    user_id           NUMBER(10)       NOT NULL,
    parent_comment_id NUMBER(10),
    comment_body      VARCHAR2(1000 CHAR) NOT NULL,
    created_at        DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_COMMENT_POST_FK FOREIGN KEY (post_id) REFERENCES XIU_COMMUNITY_POST(post_id),
    CONSTRAINT XIU_COMMENT_USER_FK FOREIGN KEY (user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_COMMENT_PARENT_FK FOREIGN KEY (parent_comment_id) REFERENCES XIU_POST_COMMENT(comment_id)
);

CREATE TABLE XIU_TEMPLATE (
    template_id     NUMBER(10)       CONSTRAINT XIU_TEMPLATE_PK PRIMARY KEY,
    developer_id    NUMBER(10)       NOT NULL,
    title           VARCHAR2(160 CHAR) NOT NULL,
    category        VARCHAR2(80 CHAR),
    description     VARCHAR2(1000 CHAR),
    template_status VARCHAR2(20 CHAR) DEFAULT '草稿' NOT NULL,
    created_at      DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_TEMPLATE_DEVELOPER_FK FOREIGN KEY (developer_id) REFERENCES XIU_DEVELOPER_PROFILE(developer_id),
    CONSTRAINT XIU_TEMPLATE_STATUS_CK CHECK (template_status IN ('草稿', '上架', '下架'))
);

CREATE TABLE XIU_TEMPLATE_VERSION (
    version_id     NUMBER(10)       CONSTRAINT XIU_TEMPLATE_VERSION_PK PRIMARY KEY,
    template_id    NUMBER(10)       NOT NULL,
    version_no     VARCHAR2(30 CHAR) NOT NULL,
    release_notes  VARCHAR2(1000 CHAR),
    asset_uri      VARCHAR2(1000 CHAR),
    created_at     DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_VERSION_TEMPLATE_FK FOREIGN KEY (template_id) REFERENCES XIU_TEMPLATE(template_id),
    CONSTRAINT XIU_VERSION_NUMBER_UQ UNIQUE (template_id, version_no)
);

CREATE TABLE XIU_TEMPLATE_ORDER (
    template_order_id NUMBER(10)       CONSTRAINT XIU_TEMPLATE_ORDER_PK PRIMARY KEY,
    buyer_user_id     NUMBER(10)       NOT NULL,
    company_id        NUMBER(10),
    version_id        NUMBER(10)       NOT NULL,
    price             NUMBER(12,2)     NOT NULL,
    order_status      VARCHAR2(20 CHAR) DEFAULT '待支付' NOT NULL,
    ordered_at        DATE DEFAULT SYSDATE NOT NULL,
    CONSTRAINT XIU_TEMPLATE_ORDER_USER_FK FOREIGN KEY (buyer_user_id) REFERENCES XIU_USER_ACCOUNT(user_id),
    CONSTRAINT XIU_TEMPLATE_ORDER_COMPANY_FK FOREIGN KEY (company_id) REFERENCES XIU_COMPANY(company_id),
    CONSTRAINT XIU_TEMPLATE_ORDER_VERSION_FK FOREIGN KEY (version_id) REFERENCES XIU_TEMPLATE_VERSION(version_id),
    CONSTRAINT XIU_TEMPLATE_ORDER_PRICE_CK CHECK (price >= 0),
    CONSTRAINT XIU_TEMPLATE_ORDER_STATUS_CK CHECK (order_status IN ('待支付', '已支付', '已交付', '已退款', '已取消'))
);

CREATE INDEX XIU_COMPANY_MEMBER_USER_IX ON XIU_COMPANY_MEMBER(user_id);
CREATE INDEX XIU_MODEL_COMPANY_IX ON XIU_BUSINESS_MODEL(company_id);
CREATE INDEX XIU_REQUIREMENT_MODEL_IX ON XIU_REQUIREMENT(model_id);
CREATE INDEX XIU_REQUIREMENT_USER_IX ON XIU_REQUIREMENT(submitter_user_id);
CREATE INDEX XIU_PROJECT_DEVELOPER_IX ON XIU_PROJECT(developer_id);
CREATE INDEX XIU_DELIVERABLE_PROJECT_IX ON XIU_DELIVERABLE(project_id);
CREATE INDEX XIU_EXECUTION_PROJECT_IX ON XIU_EXECUTION_RECORD(project_id);
CREATE INDEX XIU_VALIDATION_DELIVERY_IX ON XIU_VALIDATION_RECORD(deliverable_id);
CREATE INDEX XIU_POST_AUTHOR_IX ON XIU_COMMUNITY_POST(author_user_id);
CREATE INDEX XIU_COMMENT_POST_IX ON XIU_POST_COMMENT(post_id);
CREATE INDEX XIU_TEMPLATE_DEVELOPER_IX ON XIU_TEMPLATE(developer_id);
CREATE INDEX XIU_VERSION_TEMPLATE_IX ON XIU_TEMPLATE_VERSION(template_id);
CREATE INDEX XIU_TEMPLATE_ORDER_BUYER_IX ON XIU_TEMPLATE_ORDER(buyer_user_id);
CREATE INDEX XIU_TEMPLATE_ORDER_VERSION_IX ON XIU_TEMPLATE_ORDER(version_id);

COMMIT;
