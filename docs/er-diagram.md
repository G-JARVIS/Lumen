# Lumen Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ refresh_tokens : "owns"
    users ||--o{ wallets : "owns"
    users ||--o{ categories : "owns_custom"
    users ||--o{ transactions : "owns"
    users ||--o{ budgets : "owns"
    users ||--o{ goals : "owns"
    users ||--o{ goal_contributions : "makes"
    users ||--o{ recurring_rules : "defines"
    users ||--o{ import_batches : "uploads"
    users ||--o{ notifications : "receives"
    users ||--o{ audit_log : "generates"

    categories ||--o{ categories : "parent_of"
    categories ||--o{ transactions : "categorizes"
    categories ||--o{ budgets : "scoped_to"
    categories ||--o{ recurring_rules : "categorizes"

    wallets ||--o{ transactions : "holds"
    wallets ||--o{ goal_contributions : "funds"
    wallets ||--o{ recurring_rules : "targets"

    import_batches ||--o{ transactions : "imports"
    goals ||--o{ goal_contributions : "receives"

    transactions ||--o{ ml_predictions : "predicted_by"
    ml_predictions ||--o{ ml_feedback : "corrected_by"

    users {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    refresh_tokens {
        uuid id PK
        uuid user_id FK
        string token_hash UK
        uuid family_id
        timestamptz expires_at
        timestamptz revoked_at
        uuid replaced_by_id
        timestamptz created_at
    }

    wallets {
        uuid id PK
        uuid user_id FK
        string name
        string type "cash|bank|upi|credit_card|savings"
        string currency
        bigint opening_balance_minor
        bigint credit_limit_minor
        boolean is_archived
        timestamptz created_at
        timestamptz updated_at
    }

    categories {
        uuid id PK
        uuid user_id FK "nullable for system"
        uuid parent_id FK
        string name
        boolean is_system
        string icon
        string colour
        timestamptz created_at
    }

    transactions {
        uuid id PK
        uuid user_id FK
        uuid wallet_id FK
        bigint amount_minor "gt 0"
        string type "income|expense|transfer"
        uuid category_id FK
        string merchant_raw
        string merchant_norm
        text description
        timestamptz occurred_at
        uuid transfer_group_id
        string source "manual|csv|simulator"
        uuid import_batch_id FK
        string row_hash "unique per user"
        timestamptz created_at
    }

    budgets {
        uuid id PK
        uuid user_id FK
        uuid category_id FK
        bigint amount_minor "gt 0"
        string period "weekly|monthly|yearly"
        date start_date
        date end_date
        timestamptz created_at
        timestamptz updated_at
    }

    goals {
        uuid id PK
        uuid user_id FK
        string name
        bigint target_amount_minor "gt 0"
        date target_date
        string status "active|completed|paused|cancelled"
        timestamptz created_at
        timestamptz updated_at
    }

    goal_contributions {
        uuid id PK
        uuid user_id FK
        uuid goal_id FK
        uuid wallet_id FK
        bigint amount_minor "gt 0"
        timestamptz contributed_at
        text note
        timestamptz created_at
    }

    recurring_rules {
        uuid id PK
        uuid user_id FK
        uuid wallet_id FK
        uuid category_id FK
        bigint amount_minor "gt 0"
        string type "income|expense|transfer"
        string frequency "daily|weekly|monthly|yearly"
        text description
        timestamptz next_run_at
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    import_batches {
        uuid id PK
        uuid user_id FK
        string source "manual|csv|simulator"
        string filename
        string status "pending|processing|completed|failed"
        int total_rows
        int imported_rows
        text error_message
        timestamptz created_at
        timestamptz completed_at
    }

    notifications {
        uuid id PK
        uuid user_id FK
        string type
        string title
        text body
        boolean is_read
        timestamptz read_at
        timestamptz created_at
    }

    audit_log {
        uuid id PK
        uuid user_id FK
        string action
        string entity_type
        uuid entity_id
        jsonb metadata_json
        string ip_address
        timestamptz created_at
    }

    ml_predictions {
        uuid id PK
        uuid txn_id FK
        string model_name
        string model_version
        string predicted_label
        numeric confidence "0 to 1"
        jsonb explanation
        timestamptz created_at
    }

    ml_feedback {
        uuid id PK
        uuid prediction_id FK
        string user_label
        timestamptz created_at
    }

    model_versions {
        uuid id PK
        string name
        string version
        jsonb metrics
        string status "training|staged|active|retired"
        timestamptz created_at
    }
```
