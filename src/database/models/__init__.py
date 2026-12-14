"""Database models."""

from src.database.models.data_migration import DataMigration
from src.database.models.deck_contributor import DeckContributor
from src.database.models.deck_review import DeckReview
from src.database.models.design_system import (
    DesignSystem,
    DesignSystemAsset,
    DesignSystemFile,
    DesignSystemTemplate,
    DesignSystemToken,
)
from src.database.models.encryption_key import EncryptionKey
from src.database.models.feedback import FeedbackConversation, SurveyResponse
from src.database.models.gateway_mcp_connection import GatewayMcpConnection
from src.database.models.generation_snapshot import GenerationSnapshot
from src.database.models.genie_space import ConfigGenieSpace
from src.database.models.google_global_credentials import GoogleGlobalCredentials
from src.database.models.google_oauth_token import GoogleOAuthToken
from src.database.models.graph_checkpoint import (
    GraphCheckpoint,
    GraphCheckpointWrite,
)
from src.database.models.graph_configuration import (
    AgentDefinitionRevision,
    AgentTestCase,
    AgentTestRun,
    GraphDraft,
    GraphDraftAgent,
    GraphRelease,
    GraphReleaseAgent,
    GraphReleaseTestRun,
)
from src.database.models.htmlit_deck import HtmlitDeck
from src.database.models.identity import AppIdentity
from src.database.models.image import ImageAsset
from src.database.models.permission import Permission, PermissionSyncState
from src.database.models.profile import ConfigProfile
from src.database.models.profile_contributor import (
    ConfigProfileContributor,
    IdentityType,
    PermissionLevel,
    ProfileContributor,  # Backward compatibility alias
)
from src.database.models.prompts import ConfigPrompts
from src.database.models.request_log import RequestLog
from src.database.models.session import (
    ChatRequest,
    ExportJob,
    SessionMessage,
    SessionSlideDeck,
    SlideDeckVersion,
    UserSession,
)
from src.database.models.slide_deck_prompt import SlideDeckPromptLibrary
from src.database.models.slide_style_library import SlideStyleLibrary
from src.database.models.slide_style_preview import SlideStylePreviewPayload
from src.database.models.usage_event import UsageEvent
from src.database.models.user_preference import UserProfilePreference
from src.database.models.workspace_setting import WorkspaceSetting

__all__ = [
    "AppIdentity",
    "AgentDefinitionRevision",
    "AgentTestCase",
    "AgentTestRun",
    "ChatRequest",
    "ConfigGenieSpace",
    "DataMigration",
    "DeckContributor",
    "DeckReview",
    "EncryptionKey",
    "ConfigProfile",
    "ConfigProfileContributor",
    "ConfigPrompts",
    "DesignSystem",
    "DesignSystemAsset",
    "DesignSystemFile",
    "DesignSystemTemplate",
    "DesignSystemToken",
    "ExportJob",
    "FeedbackConversation",
    "GatewayMcpConnection",
    "GenerationSnapshot",
    "HtmlitDeck",
    "GoogleGlobalCredentials",
    "GoogleOAuthToken",
    "GraphCheckpoint",
    "GraphCheckpointWrite",
    "GraphDraft",
    "GraphDraftAgent",
    "GraphRelease",
    "GraphReleaseAgent",
    "GraphReleaseTestRun",
    "IdentityType",
    "ImageAsset",
    "Permission",
    "PermissionLevel",
    "PermissionSyncState",
    "ProfileContributor",  # Backward compatibility alias
    "RequestLog",
    "SessionMessage",
    "SessionSlideDeck",
    "SlideDeckPromptLibrary",
    "SlideDeckVersion",
    "SlideStyleLibrary",
    "SlideStylePreviewPayload",
    "SurveyResponse",
    "UsageEvent",
    "UserProfilePreference",
    "UserSession",
    "WorkspaceSetting",
]
