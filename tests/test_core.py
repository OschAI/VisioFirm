"""The lowest layer: it imports in any order, needs no server, and keeps the names others import."""

from __future__ import annotations

import importlib
import pkgutil
import subprocess
import sys

import pytest
from pydantic import BaseModel

import visiofirm
import visiofirm.accounts
import visiofirm.core
import visiofirm.domain
import visiofirm.schemas
from visiofirm.schemas import AnnotationStyleConfig, ClassStyle, changed

LOWEST = ["visiofirm.errors", "visiofirm.config", "visiofirm.version"] + [
    found.name
    for package in (visiofirm.core, visiofirm.domain)
    for found in pkgutil.walk_packages(package.__path__, f"{package.__name__}.")
]
ACCOUNTS = [found.name for found in pkgutil.iter_modules(visiofirm.accounts.__path__, "visiofirm.accounts.")]
SCHEMAS = [found.name for found in pkgutil.iter_modules(visiofirm.schemas.__path__, "visiofirm.schemas.")]
DOCUMENTED = [
    "visiofirm",
    "visiofirm.annotypes",
    "visiofirm.cli",
    "visiofirm.client",
    "visiofirm.core",
    "visiofirm.db",
    "visiofirm.db.engine",
    "visiofirm.domain",
    "visiofirm.exporter",
    "visiofirm.plugins",
    "visiofirm.projects",
    "visiofirm.schema",
    "visiofirm.schemas",
    "visiofirm.services.agreement",
]
DOMAIN_NAMES = """
    Annotation AnnotationHead AnnotationKind BBox Box3D FrameRecord ImageRecord IncidentSource IncidentStatus
    Mask Media Polygon QueueKind RejectRouting SceneUp SetupType SignupMode SkipRouting Stage UpAxis
    UserActionName VideoRecord VideoTrack
""".split()
SCHEMA_NAMES = """
    Accepted AcceptPredictionsRequest Account AdminOrg AdminProject AdminSettings AdminToken AdminTokenIn
    AdminUser AgentChannel AgentConversation AgentDecided AgentMessage AgentMessageSent AgentProvider
    AgentProviderTest AgentSession AgentStatus AgentStopping AnalyticsTotals Annotation AnnotationBatch
    AnnotationIn AnnotationOut AnnotationPage AnnotationPatch AnnotationSave AnnotationScope
    AnnotationSetCreate AnnotationSetOut AnnotationSetPage AnnotationSets AnnotationSetSave AnnotationStyle
    AnnotationStyleConfig AnnotationSummary AnnotationTypeOut AnnotatorSettings ApiKey AssignmentCreate
    AssignmentResult AttributeDef AuditOut BackendInfo BatchSaved BatchStored Box3D Box3DIn BulkAction
    BulkChange BulkRequest CameraOut changed ChunkAccepted ClassBalance ClassBalanceRow ClassChange
    ClassesAdd ClassesOrder ClassesResult ClassMerge ClassMetrics ClassRename ClassSchemaIn ClassSchemaOut
    ClassStyle ClientErrorIn ClientErrorOut ColumnCreate ColumnFormat ColumnSource ColumnUpdate
    ColumnValueOut CommentCreate CommentKind CommentOut CommentPatch CommitIn CommitOut CompareObject
    CompareParticipant Comparison Confidence ConfusionMatrix ConnectedAgent Count Crumb DayAnalytics Deleted
    DeleteImagesRequest DeliveryStatus DepthModelOut DepthOut DepthRequest DetectOut DetectRequest
    DeviceInfo DevicePreference ErrorResponse EvaluationOut EvaluationRequest EvaluationResult Exporters
    ExportRequest FieldComparison FileAssembled FilterGroup FilterNode FilterOp FilterRule FlagIn FlagOut
    FlagResolve FrameAnnotations FrameOut GithubIssue Granularity GridView GuideAck GuideOut Health
    IgnoredAnnotationFile ImageCountsOut ImageHistory ImageOut ImagePage ImagePosition ImageTask
    ImportRequest ImportResult Incident IncidentDetail IncidentEvent IncidentKpis IncidentSettings
    IncidentSettingsUpdate IncidentSource IncidentStatus IncidentStatusIn IncidentSummary InvitationCreated
    InvitationIn InvitationOut IssueCategory ItemErrorCounts ItemMetaIn ItemMetaOut ItemMetaPatch
    ItemResponseOut ItemResponseSave ItemsMetaIn JobCounts JobStatus Kpis LabelingGuide LanguageCode
    Legibility LiftRequest Live LiveJob LlmModelUsage LlmTotals LlmUsage Mask MaskIn MAX_BATCH_IMAGES
    McpClientOut McpConnected McpDisconnected McpInstalled McpSnippetsOut McpStatus McpSwitched Media
    MemberOut MemberUpsert MetaApplied ModelCatalog NextTask OcrEngineInfo OcrLanguageMetrics OcrMetrics
    OcrRegionIn OcrRegionOut OcrRequest OcrResult OrganisationCreate OrganisationOut OrgUsage Overview
    PairAgreement PasskeyCreate PasskeyOut PasskeyRename PasswordChange PasswordConfirm PersonAnalytics
    Polygon PreannotateRequest PreannotationDefaults PredictionRunOut PredictionsPut Preferences
    ProjectAnalytics ProjectColumnOut ProjectCreate ProjectDetail ProjectOwner ProjectSchemaDocument
    ProjectSettings ProjectSettingsUpdate ProjectStatisticsOut ProjectSummary ProjectTask ProjectTransfer
    QueueKind QueueOut ReadingOrderRequest ReadingOrderResult RecoveryCodes RefOut RejectedFile
    RejectRouting RelabelRequest ResponseValidation ReviewDecision RunKind SampleProject SampleProjectCreate
    SaveAction Saved SavedAnnotation SaveResult SceneConvert SceneOut ScenePoint SceneUp SceneUpIn Schema
    SchemaApplyResult SchemaImpact SchemaUpdate SchemaVersionOut SegmentClient SegmentOut SegmentRequest
    SessionOut SetAnnotator SetStart SetupType ShortcutAction Shortcuts ShortcutsPatch ShortcutsReplace
    ShortcutWarning SignupIn SignupMode SignupSettings SimilarImage SimilarityQuery SizeBuckets Skeleton
    SkipRequest SkipRouting SPARK_DAYS Stage Storage StorageItem SuggestedName TagIn TaskAgreement
    TaskCreate TaskEvaluation TaskHolder TaskKey TaskOut TaskUpdate TemplateCreate TemplateOut TextMatch
    TextMeta TextScript TextSearch TimelineItemIn TimelineItemOut TimeRecorded TimeReport
    TokenCreated TokenIn TokenOut TokenScope TrackAttributeOut TrackAttributeSet TrackCreate TrackingOptions
    TrackOut TrackRequest TrackUpdate TwoFactorCode TwoFactorEnrolment TwoFactorStatus UncertainImageOut
    UncertaintyOrder UncertaintyOut UndoRequest UndoResult UpAxis UploadCreated UploadResult UploadStatus
    Usage UsageDay UserAction UserActionName ValidationIssue VersionStatus VideoOut Visibility
    VisibilityChange WebhookCreate WebhookCreated WebhookDelivery WebhookEvents WebhookOut WebhookScope
    WebhookUpdate WorkflowSettings
""".split()


def _python(code: str) -> None:
    run = subprocess.run([sys.executable, "-W", "error", "-c", code], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


@pytest.mark.parametrize("module", [*LOWEST, *ACCOUNTS, *SCHEMAS, *DOCUMENTED])
def test_a_module_can_be_the_first_one_imported(module: str) -> None:
    _python(f"import {module}")


def test_the_lowest_layer_loads_no_database_server_or_image_library() -> None:
    _python(
        f"import sys, {', '.join(LOWEST)}\n"
        "found = {'sqlalchemy', 'fastapi', 'starlette', 'cv2', 'scipy', 'torch'} & set(sys.modules)\n"
        "assert not found, found"
    )


def test_domain_exports_the_names_it_had_as_one_module() -> None:
    assert sorted(visiofirm.domain.__all__) == sorted(DOMAIN_NAMES)
    assert all(hasattr(visiofirm.domain, name) for name in DOMAIN_NAMES)


def test_schemas_exports_the_names_it_had_as_one_module() -> None:
    assert set(SCHEMA_NAMES) <= set(visiofirm.schemas.__all__)
    assert all(hasattr(visiofirm.schemas, name) for name in SCHEMA_NAMES)


@pytest.mark.parametrize("module", SCHEMAS)
def test_schemas_exports_every_model_of_its_modules(module: str) -> None:
    models = {
        name
        for name, value in vars(importlib.import_module(module)).items()
        if isinstance(value, type) and issubclass(value, BaseModel) and value.__module__ == module
    }
    assert models <= set(visiofirm.schemas.__all__)


def test_every_public_name_of_the_package_resolves_to_its_own() -> None:
    assert len(visiofirm.__all__) == 26
    for name in visiofirm.__all__:
        assert getattr(visiofirm, name).__name__ == name if name != "__version__" else visiofirm.__version__
    with pytest.raises(AttributeError, match="no attribute 'nothing'"):
        _ = visiofirm.nothing


def test_changed_takes_only_the_given_fields_none_and_unknown_ones_included() -> None:
    current = AnnotationStyleConfig(version=3, defaults=ClassStyle(stroke_color="#fff", stroke_width=2))
    given = AnnotationStyleConfig.model_validate({"defaults": {"stroke_color": None}, "zoom": 2, "json": 1})
    result = changed(current, given)
    assert result.model_dump(exclude_unset=True) == {
        "version": 3,
        "defaults": {"stroke_color": None},
        "zoom": 2,
        "json": 1,
    }
    assert result.defaults is given.defaults
    assert changed(current, AnnotationStyleConfig()) == current
