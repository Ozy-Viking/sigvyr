use miette::Diagnostic;
pub use miette::Result;
use thiserror::Error;

#[derive(Debug, Diagnostic, Error)]
pub enum SigningError {
    #[error("InvalidKey")]
    InvalidKey,
}

#[derive(Debug, Diagnostic, Error)]
pub enum HashError {
    #[error("InvalidKey")]
    InvalidKey,
}
