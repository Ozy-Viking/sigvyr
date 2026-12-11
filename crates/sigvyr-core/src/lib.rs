//! Core types and traits shared by every sigvyr backend.
//!
//! **Early development:** this release reserves the crate name and has no
//! public API yet.
pub mod error;
use error::*;

pub mod prelude {
    pub use super::error::*;
}

pub trait SigningProvider {
    fn name(&self) -> &str;

    fn list_keys(&self) -> Result<Vec<KeyInfo>, SigningError>;

    fn public_key(&self, key: &KeyId) -> Result<PublicKey, SigningError>;

    fn capabilities(&self, key: &KeyId) -> Result<KeyCapabilities, SigningError>;

    fn sign(&self, key: &KeyId, request: &SigningRequest) -> Result<Signature, SigningError>;
}

pub struct KeyId(String);

pub struct PublicKey;
pub struct SecretKey;

pub struct KeyCapabilities(Vec<KeyCapability>);

#[derive(Debug, PartialEq, Eq)]
pub enum KeyCapability {
    Sign,
}

pub struct KeyInfo {}
pub struct SigningRequest {}
pub enum Signature {}
