"""Wire contracts.

Pydantic models for everything crossing the HTTP boundary.  Internal values
stay as the dataclasses in :mod:`visiofirm.domain`; these exist to validate
what clients send, to document the API in OpenAPI, and to pin the JSON shape
the annotation UI depends on.

Each feature has its module, which the application imports from; every name is importable from here too,
with the types of the lower layers they are made of.
"""

from visiofirm.annotypes import ProjectTask
from visiofirm.config import DevicePreference
from visiofirm.core.fields import AttributeDef
from visiofirm.core.skeletons import Skeleton
from visiofirm.domain import (
    Annotation,
    Box3D,
    IncidentSource,
    IncidentStatus,
    Mask,
    Media,
    Polygon,
    QueueKind,
    RejectRouting,
    SceneUp,
    SetupType,
    SignupMode,
    SkipRouting,
    Stage,
    UpAxis,
    UserActionName,
)
from visiofirm.schema.document import ColumnFormat, ColumnSource, ProjectSchemaDocument
from visiofirm.schemas.account import Account, ApiKey, Preferences
from visiofirm.schemas.administration import (
    AdminOrg,
    AdminProject,
    AdminSettings,
    AdminToken,
    AdminTokenIn,
    AdminUser,
    AuditOut,
    ConnectedAgent,
    Count,
    Kpis,
    Live,
    LiveJob,
    OrgUsage,
    Overview,
    SignupIn,
    SignupSettings,
    Storage,
    StorageItem,
    Usage,
    UsageDay,
    UserAction,
)
from visiofirm.schemas.agent import (
    AgentChannel,
    AgentConversation,
    AgentDecided,
    AgentMessage,
    AgentMessageSent,
    AgentProvider,
    AgentProviderTest,
    AgentSession,
    AgentStatus,
    AgentStopping,
    DecisionIn,
    LlmModelUsage,
    LlmTotals,
    LlmUsage,
    McpClientOut,
    McpConnect,
    McpConnected,
    McpDisconnected,
    McpInstalled,
    McpSnippets,
    McpSnippetsOut,
    McpStatus,
    McpSwitch,
    McpSwitched,
    MessageIn,
    ProviderIn,
    ProviderPatch,
    SessionIn,
    ToolCall,
)
from visiofirm.schemas.analytics import (
    AnalyticsTotals,
    DayAnalytics,
    PersonAnalytics,
    ProjectAnalytics,
    TimeRecorded,
    TimeReport,
)
from visiofirm.schemas.annotations import (
    AnnotationIn,
    AnnotationOut,
    AnnotationPage,
    AnnotationPatch,
    AnnotationSave,
    AnnotationScope,
    Box3DIn,
    BulkChange,
    FrameAnnotations,
    Granularity,
    ImageAnnotationSave,
    LanguageCode,
    Legibility,
    MaskIn,
    RelabelRequest,
    SaveOptions,
    SaveResult,
    TextMeta,
    TextScript,
)
from visiofirm.schemas.assists import (
    DetectOut,
    DetectRequest,
    FlagIn,
    FlagOut,
    FlagResolve,
    GuideAck,
    GuideOut,
    LabelingGuide,
    SimilarImage,
    SimilarityQuery,
    UndoRequest,
    UndoResult,
)
from visiofirm.schemas.base import (
    Confidence,
    Deleted,
    ErrorResponse,
    Health,
    JobCounts,
    JobStatus,
    Saved,
    Schema,
    changed,
)
from visiofirm.schemas.batch import MAX_BATCH_IMAGES, AnnotationBatch, BatchSaved
from visiofirm.schemas.bulk import BulkAction, BulkRequest
from visiofirm.schemas.classes import (
    AnnotationTypeOut,
    AskOfClasses,
    AskToAdd,
    AskToDelete,
    AskToMerge,
    AskToRecolour,
    AskToRename,
    AskToReorder,
    ClassBalance,
    ClassBalanceRow,
    ClassChange,
    ClassDelete,
    ClassesAdd,
    ClassesOrder,
    ClassesResult,
    ClassMerge,
    ClassRename,
    ClassRenameByName,
    ClassRequestOut,
    ClassSchemaIn,
    ClassSchemaOut,
    SizeBuckets,
    TaskCreate,
    TaskKey,
    TaskOut,
    TaskUpdate,
)
from visiofirm.schemas.comments import CommentCreate, CommentKind, CommentOut, CommentPatch, IssueCategory
from visiofirm.schemas.exports import ExportContents, ExportRequest, ExportScope, MissingFiles
from visiofirm.schemas.filters import FilterGroup, FilterNode, FilterOp, FilterRule
from visiofirm.schemas.images import (
    ColumnValueOut,
    DeleteImagesRequest,
    FrameOut,
    GridView,
    ImageCountsOut,
    ImageOut,
    ImagePage,
    ImagePosition,
    SetAnnotator,
    TaskHolder,
    VideoOut,
)
from visiofirm.schemas.incidents import (
    SPARK_DAYS,
    ClientErrorIn,
    ClientErrorOut,
    Crumb,
    Exporters,
    GithubIssue,
    Incident,
    IncidentDetail,
    IncidentEvent,
    IncidentKpis,
    IncidentSettings,
    IncidentSettingsUpdate,
    IncidentStatusIn,
    IncidentSummary,
)
from visiofirm.schemas.labels import (
    ColumnCreate,
    ColumnUpdate,
    ItemMetaIn,
    ItemMetaOut,
    ItemMetaPatch,
    ItemResponseOut,
    ItemResponseSave,
    ItemsMetaIn,
    MetaApplied,
    ProjectColumnOut,
    ResponseValidation,
    SchemaApplyResult,
    SchemaImpact,
    SchemaUpdate,
    SchemaVersionOut,
    TemplateCreate,
    TemplateOut,
    TimelineItemIn,
    TimelineItemOut,
    ValidationIssue,
)
from visiofirm.schemas.ocr import (
    OcrRegionIn,
    OcrRegionOut,
    OcrRequest,
    OcrResult,
    ReadingOrderRequest,
    ReadingOrderResult,
    TextMatch,
    TextSearch,
)
from visiofirm.schemas.organisations import (
    InvitationCreated,
    InvitationIn,
    InvitationOut,
    MemberOut,
    MemberUpsert,
    OrganisationCreate,
    OrganisationOut,
)
from visiofirm.schemas.predictions import (
    Accepted,
    AcceptPredictionsRequest,
    BackendInfo,
    DeviceInfo,
    ModelCatalog,
    OcrEngineInfo,
    PreannotateRequest,
    PredictionsPut,
)
from visiofirm.schemas.projects import (
    AnnotationStyle,
    AnnotationStyleConfig,
    ClassLockOut,
    ClassStyle,
    ImportRequest,
    ImportResult,
    PreannotationDefaults,
    ProjectCreate,
    ProjectDetail,
    ProjectOwner,
    ProjectSettings,
    ProjectSettingsUpdate,
    ProjectStatisticsOut,
    ProjectSummary,
    ProjectTransfer,
    SampleProject,
    SampleProjectCreate,
    SuggestedName,
    Visibility,
    VisibilityChange,
)
from visiofirm.schemas.runs import (
    ClassMetrics,
    ConfusionMatrix,
    EvaluationOut,
    EvaluationRequest,
    EvaluationResult,
    ItemErrorCounts,
    OcrLanguageMetrics,
    OcrMetrics,
    PredictionRunOut,
    RunKind,
    TaskEvaluation,
    UncertainImageOut,
    UncertaintyOrder,
    UncertaintyOut,
)
from visiofirm.schemas.scenes import (
    CameraOut,
    DepthModelOut,
    DepthOut,
    DepthRequest,
    LiftRequest,
    SceneConvert,
    SceneOut,
    ScenePoint,
    SceneUpIn,
)
from visiofirm.schemas.security import (
    PasskeyCreate,
    PasskeyOut,
    PasskeyRename,
    PasswordChange,
    PasswordConfirm,
    RecoveryCodes,
    SessionOut,
    TokenCreated,
    TokenIn,
    TokenOut,
    TokenScope,
    TwoFactorCode,
    TwoFactorEnrolment,
    TwoFactorStatus,
)
from visiofirm.schemas.segment import SegmentClient, SegmentOut, SegmentRequest
from visiofirm.schemas.sets import (
    AnnotationSetCreate,
    AnnotationSetOut,
    AnnotationSetPage,
    AnnotationSets,
    AnnotationSetSave,
    CompareObject,
    CompareParticipant,
    Comparison,
    FieldComparison,
    ImageHistory,
    PairAgreement,
    SaveAction,
    SavedAnnotation,
    SetStart,
    TaskAgreement,
)
from visiofirm.schemas.shortcuts import (
    ShortcutAction,
    Shortcuts,
    ShortcutsPatch,
    ShortcutsReplace,
    ShortcutWarning,
)
from visiofirm.schemas.tracks import (
    FrameSave,
    TrackAttributeOut,
    TrackAttributeSet,
    TrackChanged,
    TrackCreate,
    TrackingOptions,
    TrackMerge,
    TrackOut,
    TrackPutBack,
    TrackRequest,
    TrackSplit,
    TrackUpdate,
    TrackValues,
    VideoSave,
    VideoSaved,
    WholeTrackChange,
)
from visiofirm.schemas.uploads import (
    AnnotationSummary,
    BatchStored,
    ChunkAccepted,
    FileAssembled,
    FoundClass,
    IgnoredAnnotationFile,
    RejectedFile,
    UploadCreated,
    UploadResult,
    UploadStatus,
)
from visiofirm.schemas.versions import CommitIn, CommitOut, RefOut, TagIn, VersionStatus
from visiofirm.schemas.webhooks import (
    DeliveryStatus,
    WebhookCreate,
    WebhookCreated,
    WebhookDelivery,
    WebhookEvents,
    WebhookOut,
    WebhookScope,
    WebhookUpdate,
)
from visiofirm.schemas.workflow import (
    AnnotatorSettings,
    AssignmentCreate,
    AssignmentResult,
    ImageTask,
    NextTask,
    QueueOut,
    ReviewDecision,
    SkipRequest,
    WorkflowSettings,
)

__all__ = ["Annotation", "AttributeDef", "Box3D", "ColumnFormat", "ColumnSource", "DevicePreference"]
__all__ += ["IncidentSource", "IncidentStatus", "Mask", "Media", "Polygon", "ProjectSchemaDocument"]
__all__ += ["ProjectTask", "QueueKind", "RejectRouting", "SceneUp", "SetupType", "SignupMode", "Skeleton"]
__all__ += ["SkipRouting", "Stage", "UpAxis", "UserActionName"]
__all__ += ["Account", "ApiKey", "Preferences"]
__all__ += ["AdminOrg", "AdminProject", "AdminSettings", "AdminToken", "AdminTokenIn", "AdminUser"]
__all__ += ["AuditOut", "ConnectedAgent", "Count", "Kpis", "Live", "LiveJob", "OrgUsage", "Overview"]
__all__ += ["SignupIn", "SignupSettings", "Storage", "StorageItem", "Usage", "UsageDay", "UserAction"]
__all__ += ["AgentChannel", "AgentConversation", "AgentDecided", "AgentMessage", "AgentMessageSent"]
__all__ += ["AgentProvider", "AgentProviderTest", "AgentSession", "AgentStatus", "AgentStopping"]
__all__ += ["LlmModelUsage", "LlmTotals", "LlmUsage", "McpClientOut", "McpConnected", "McpDisconnected"]
__all__ += ["McpInstalled", "McpSnippetsOut", "McpStatus", "McpSwitched"]
__all__ += ["AnalyticsTotals", "DayAnalytics", "PersonAnalytics", "ProjectAnalytics", "TimeRecorded"]
__all__ += ["TimeReport"]
__all__ += ["AnnotationIn", "AnnotationOut", "AnnotationPage", "AnnotationPatch", "AnnotationSave"]
__all__ += ["ImageAnnotationSave", "SaveOptions"]
__all__ += ["AnnotationScope", "Box3DIn", "BulkChange", "FrameAnnotations", "Granularity", "LanguageCode"]
__all__ += ["Legibility", "MaskIn", "RelabelRequest", "SaveResult", "TextMeta", "TextScript"]
__all__ += ["DetectOut", "DetectRequest", "FlagIn", "FlagOut", "FlagResolve", "GuideAck", "GuideOut"]
__all__ += ["LabelingGuide", "SimilarImage", "SimilarityQuery", "UndoRequest", "UndoResult"]
__all__ += ["Confidence", "Deleted", "ErrorResponse", "Health", "JobCounts", "JobStatus", "Saved", "Schema"]
__all__ += ["changed"]
__all__ += ["MAX_BATCH_IMAGES", "AnnotationBatch", "BatchSaved"]
__all__ += ["BulkAction", "BulkRequest"]
__all__ += ["AnnotationTypeOut", "ClassBalance", "ClassBalanceRow", "ClassChange", "ClassMerge"]
__all__ += [
    "ClassDelete",
    "ClassRename",
    "ClassRenameByName",
    "ClassSchemaIn",
    "ClassSchemaOut",
    "ClassesAdd",
    "ClassesOrder",
    "ClassesResult",
]
__all__ += ["AskToAdd", "AskToDelete", "AskToMerge", "AskToRecolour", "AskToRename", "AskToReorder"]
__all__ += ["AskOfClasses", "ClassRequestOut"]
__all__ += ["SizeBuckets", "TaskCreate", "TaskKey", "TaskOut", "TaskUpdate"]
__all__ += ["CommentCreate", "CommentKind", "CommentOut", "CommentPatch", "IssueCategory"]
__all__ += ["ExportContents", "ExportRequest", "ExportScope", "MissingFiles"]
__all__ += ["FilterGroup", "FilterNode", "FilterOp", "FilterRule"]
__all__ += ["ColumnValueOut", "DeleteImagesRequest", "FrameOut", "GridView", "ImageCountsOut", "ImageOut"]
__all__ += ["ImagePage", "ImagePosition", "SetAnnotator", "TaskHolder", "VideoOut"]
__all__ += ["SPARK_DAYS", "ClientErrorIn", "ClientErrorOut", "Crumb", "Exporters", "GithubIssue"]
__all__ += ["Incident", "IncidentDetail", "IncidentEvent", "IncidentKpis", "IncidentSettings"]
__all__ += ["IncidentSettingsUpdate", "IncidentStatusIn", "IncidentSummary"]
__all__ += ["ColumnCreate", "ColumnUpdate", "ItemMetaIn", "ItemMetaOut", "ItemMetaPatch", "ItemResponseOut"]
__all__ += ["ItemResponseSave", "ItemsMetaIn", "MetaApplied", "ProjectColumnOut", "ResponseValidation"]
__all__ += ["SchemaApplyResult", "SchemaImpact", "SchemaUpdate", "SchemaVersionOut", "TemplateCreate"]
__all__ += ["TemplateOut", "TimelineItemIn", "TimelineItemOut", "ValidationIssue"]
__all__ += ["OcrRegionIn", "OcrRegionOut", "OcrRequest", "OcrResult", "ReadingOrderRequest"]
__all__ += ["ReadingOrderResult", "TextMatch", "TextSearch"]
__all__ += ["InvitationCreated", "InvitationIn", "InvitationOut", "MemberOut", "MemberUpsert"]
__all__ += ["OrganisationCreate", "OrganisationOut"]
__all__ += ["AcceptPredictionsRequest", "Accepted", "BackendInfo", "DeviceInfo", "ModelCatalog"]
__all__ += ["OcrEngineInfo", "PreannotateRequest", "PredictionsPut"]
__all__ += ["ClassLockOut"]
__all__ += ["AnnotationStyle", "AnnotationStyleConfig", "ClassStyle", "ImportRequest", "ImportResult"]
__all__ += ["PreannotationDefaults", "ProjectCreate", "ProjectDetail", "ProjectOwner", "ProjectSettings"]
__all__ += ["ProjectSettingsUpdate", "ProjectStatisticsOut", "ProjectSummary", "ProjectTransfer"]
__all__ += ["SampleProject", "SampleProjectCreate", "SuggestedName", "Visibility", "VisibilityChange"]
__all__ += ["ClassMetrics", "ConfusionMatrix", "EvaluationOut", "EvaluationRequest", "EvaluationResult"]
__all__ += ["ItemErrorCounts", "OcrLanguageMetrics", "OcrMetrics", "PredictionRunOut", "RunKind"]
__all__ += ["TaskEvaluation", "UncertainImageOut", "UncertaintyOrder", "UncertaintyOut"]
__all__ += ["CameraOut", "DepthModelOut", "DepthOut", "DepthRequest", "LiftRequest", "SceneConvert"]
__all__ += ["SceneOut", "ScenePoint", "SceneUpIn"]
__all__ += ["PasskeyCreate", "PasskeyOut", "PasskeyRename", "PasswordChange", "PasswordConfirm"]
__all__ += ["RecoveryCodes", "SessionOut", "TokenCreated", "TokenIn", "TokenOut", "TokenScope"]
__all__ += ["TwoFactorCode", "TwoFactorEnrolment", "TwoFactorStatus"]
__all__ += ["SegmentClient", "SegmentOut", "SegmentRequest"]
__all__ += ["AnnotationSetCreate", "AnnotationSetOut", "AnnotationSetPage", "AnnotationSetSave"]
__all__ += ["AnnotationSets", "CompareObject", "CompareParticipant", "Comparison", "FieldComparison"]
__all__ += ["ImageHistory", "PairAgreement", "SaveAction", "SavedAnnotation", "SetStart", "TaskAgreement"]
__all__ += ["ShortcutAction", "ShortcutWarning", "Shortcuts", "ShortcutsPatch", "ShortcutsReplace"]
__all__ += ["TrackAttributeOut", "TrackAttributeSet", "TrackCreate", "TrackOut", "TrackRequest"]
__all__ += ["TrackUpdate", "TrackingOptions"]
__all__ += ["TrackChanged", "TrackMerge", "TrackPutBack", "TrackSplit", "TrackValues"]
__all__ += ["FrameSave", "VideoSave", "VideoSaved", "WholeTrackChange"]
__all__ += [
    "AnnotationSummary",
    "BatchStored",
    "ChunkAccepted",
    "FileAssembled",
    "FoundClass",
    "IgnoredAnnotationFile",
]
__all__ += ["RejectedFile", "UploadCreated", "UploadResult", "UploadStatus"]
__all__ += ["CommitIn", "CommitOut", "RefOut", "TagIn", "VersionStatus"]
__all__ += ["DeliveryStatus", "WebhookCreate", "WebhookCreated", "WebhookDelivery", "WebhookEvents"]
__all__ += ["WebhookOut", "WebhookScope", "WebhookUpdate"]
__all__ += ["AnnotatorSettings", "AssignmentCreate", "AssignmentResult", "ImageTask", "NextTask"]
__all__ += ["QueueOut", "ReviewDecision", "SkipRequest", "WorkflowSettings"]
__all__ += ["DecisionIn", "McpConnect", "McpSnippets", "McpSwitch", "MessageIn"]
__all__ += ["ProviderIn", "ProviderPatch", "SessionIn", "ToolCall"]
