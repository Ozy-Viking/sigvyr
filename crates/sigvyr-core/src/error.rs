use miette::Diagnostic;
pub use miette::Result;
use thiserror::Error;

use crate::{HashAlgorithm, XofAlgorithm};

#[derive(Debug, Diagnostic, Error)]
pub enum SigningError {
    #[error("InvalidKey")]
    InvalidKey,
}

#[derive(Debug, Diagnostic, Error)]
pub enum HashError {
    #[error("Invalid algorithm supplied: {0:?}")]
    InvalidAlgorithm(HashAlgorithm),
    #[error("Xof isn't supported for {0:?}")]
    UnsupportedXof(&'static str),
    #[error("Unsupported XOF algorithm: {0:?}")]
    InvalidXofAlgorithm(XofAlgorithm),
    #[error("Could not allocate {output_len} bytes for XOF output")]
    XofOutputAllocation {
        output_len: usize,
        #[source]
        source: std::collections::TryReserveError,
    },
}
