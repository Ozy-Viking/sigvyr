//! Universal cryptographic signing and verification.
//!
//! This is the umbrella crate for the sigvyr project.
//!
//! **Early development:** this release reserves the crate name and has no
//! public API yet.

pub mod cli;

pub mod prelude {
    pub use super::cli::Cli;
    pub use sigvyr_core::prelude::*;
}
