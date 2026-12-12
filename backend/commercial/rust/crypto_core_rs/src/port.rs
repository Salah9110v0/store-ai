//! The Rust port of `crypto_core.py`.

#![forbid(unsafe_code)]

use hmac::{Hmac, Mac};
use pbkdf2::pbkdf2_hmac;
use sha2::{Digest, Sha256};
use subtle::ConstantTimeEq;

type HmacSha256 = Hmac<Sha256>;

const LICENSE_SALT_PARTS: [&str; 5] = ["StoreAI", "Commercial", "2026", "HMAC", "V1"];

const SENSITIVE_COL_TOKENS: [&str; 11] = [
    "cost_price",
    "cost",
    "unit_cost",
    "margin",
    "profit",
    "gross_profit",
    "net_profit",
    "تكلفة",
    "رأس المال",
    "الربح",
    "هامش",
];

fn signing_secret() -> [u8; 32] {
    let raw = format!("{}::JordanRetailAI", LICENSE_SALT_PARTS.join("|"));
    let mut hasher = Sha256::new();
    hasher.update(raw.as_bytes());
    hasher.finalize().into()
}

/// Port of `compute_hwid_digest` (`crypto_core.py:26`).
pub fn compute_hwid_digest(
    node_name: String,
    machine_arch: String,
    mac_node: String,
    machine_guid: String,
) -> Result<String, String> {
    let n = if node_name.is_empty() {
        "host".to_string()
    } else {
        node_name
    };
    let a = if machine_arch.is_empty() {
        "arch".to_string()
    } else {
        machine_arch
    };
    let mut parts = vec![n, a, mac_node];
    if !machine_guid.is_empty() {
        parts.push(machine_guid);
    }
    let joined = parts.join("|");
    let mut hasher = Sha256::new();
    hasher.update(joined.as_bytes());
    let digest_hex = hex::encode_upper(hasher.finalize());
    Ok(format!(
        "{}-{}-{}-{}",
        &digest_hex[0..4],
        &digest_hex[4..8],
        &digest_hex[8..12],
        &digest_hex[12..16]
    ))
}

/// Port of `generate_license_key_core` (`crypto_core.py:35`).
pub fn generate_license_key_core(hwid: String, plan: String) -> Result<String, String> {
    let clean_hwid = hwid.trim().to_uppercase();
    let plan_src = if plan.is_empty() {
        "PRO"
    } else {
        plan.as_str()
    };
    let truncated_plan: String = plan_src.trim().to_uppercase().chars().take(4).collect();
    let clean_plan = if truncated_plan.is_empty() {
        "PRO".to_string()
    } else {
        truncated_plan
    };

    let msg = format!("{clean_hwid}|{clean_plan}");
    let secret = signing_secret();
    let mut mac = HmacSha256::new_from_slice(&secret)
        .map_err(|e| format!("RuntimeError: HMAC key error: {e}"))?;
    mac.update(msg.as_bytes());
    let sig_hex = hex::encode_upper(mac.finalize().into_bytes());
    Ok(format!(
        "STAI-{}-{}-{}-{}-{}",
        clean_plan,
        &sig_hex[0..4],
        &sig_hex[4..8],
        &sig_hex[8..12],
        &sig_hex[12..16]
    ))
}

/// Port of `verify_license_key_core` (`crypto_core.py:44`).
pub fn verify_license_key_core(hwid: String, key: String) -> Result<bool, String> {
    let cleaned = key.trim().to_uppercase();
    let parts: Vec<&str> = cleaned.split('-').collect();
    if parts.len() != 6 || parts[0] != "STAI" || parts[1].is_empty() {
        return Ok(false);
    }
    let expected = generate_license_key_core(hwid, parts[1].to_string())?;
    let is_eq: bool = cleaned.as_bytes().ct_eq(expected.as_bytes()).into();
    Ok(is_eq)
}

/// Port of `hash_pin_core` (`crypto_core.py:54`).
pub fn hash_pin_core(pin: String, salt_hex: String) -> Result<String, String> {
    let compact_salt: String = salt_hex
        .chars()
        .filter(|c| !c.is_ascii_whitespace())
        .collect();
    let Ok(salt_bytes) = hex::decode(compact_salt) else {
        return Ok(String::new());
    };
    let mut dk = [0u8; 32];
    pbkdf2_hmac::<Sha256>(pin.as_bytes(), &salt_bytes, 100_000, &mut dk);
    Ok(hex::encode(dk))
}

/// Port of `verify_pin_core` (`crypto_core.py:64`).
pub fn verify_pin_core(
    pin: String,
    salt_hex: String,
    expected_hex: String,
) -> Result<bool, String> {
    let expected = expected_hex.trim().to_lowercase();
    if expected.is_empty() {
        return Ok(false);
    }
    let candidate = hash_pin_core(pin, salt_hex)?;
    if candidate.is_empty() {
        return Ok(false);
    }
    let is_eq: bool = candidate.as_bytes().ct_eq(expected.as_bytes()).into();
    Ok(is_eq)
}

/// Port of `is_sensitive_column_core` (`crypto_core.py:75`).
pub fn is_sensitive_column_core(col_name: String) -> Result<bool, String> {
    let low = col_name.trim().to_lowercase();
    Ok(SENSITIVE_COL_TOKENS.iter().any(|tok| low.contains(tok)))
}
