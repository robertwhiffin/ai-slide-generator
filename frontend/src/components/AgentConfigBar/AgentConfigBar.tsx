/**
 * AgentConfigBar — inline agent configuration panel shown above the chat input.
 *
 * Renders:
 *  - Active tools as removable chips
 *  - "Add Tool" button that opens ToolPicker
 *  - Style selector dropdown
 *  - Deck prompt selector dropdown
 *  - "Save as Profile" / "Load Profile" actions
 */

import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { X, Save, FolderOpen, Loader2, ChevronDown, ChevronUp, ExternalLink } from 'lucide-react';
import { useAgentConfig } from '../../contexts/AgentConfigContext';
import { useSession } from '../../contexts/SessionContext';
import { configApi } from '../../api/config';
import type { SlideStyle, DeckPrompt, DesignSystemSummary, DesignSystemTemplate } from '../../api/config';
import type { McpAgentName, AvailableTool, GenieTool, ProfileSummary, ToolEntry, MCPTool, VectorIndexTool, ModelEndpointTool, AgentBricksTool } from '../../types/agentConfig';
import { TOOL_TYPE_BADGE_LABELS, TOOL_TYPE_COLORS, MCP_AGENT_LABELS } from '../../types/agentConfig';
import { api } from '../../services/api';
import { GatewayChipStatus } from './GatewayChipStatus';
import { ToolPicker } from './ToolPicker';
import { McpAgentChoice } from './McpAgentChoice';
import GenieDetailPanel from './GenieDetailPanel';
import ToolDetailPanel from './ToolDetailPanel';
import type { ToolPreviewData } from './ToolDetailPanel';
import { SlideStylePreviewThumbnail } from '../config/SlideStylePreviewFrame';

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

/** Removable chip for an active tool, with type-specific color badge. */
const ToolChip: React.FC<{
  tool: ToolEntry;
  onRemove: () => void;
  onEdit?: () => void;
  sessionId?: string | null;
}> = ({ tool, onRemove, onEdit, sessionId }) => {
  const { storedDeckMode, selectedDeckMode } = useSession();
  const legacyDeck = (storedDeckMode ?? selectedDeckMode) === 'legacy';
  const droppedOnAgentDeck = !legacyDeck
    && (tool.type === 'vector_index' || tool.type === 'agent_bricks' || tool.type === 'model_endpoint');
  const label = tool.type === 'genie_one'
    ? 'Genie One'
    : tool.type === 'gateway_mcp'
    ? tool.display_name
    : tool.type === 'genie'
    ? tool.space_name
    : tool.type === 'mcp'
    ? tool.server_name
    : tool.endpoint_name;

  const conversationId = tool.type === 'genie' ? tool.conversation_id : undefined;
  const spaceId = tool.type === 'genie' ? tool.space_id : undefined;

  const colorClasses = TOOL_TYPE_COLORS[tool.type];
  const badgeLabel = TOOL_TYPE_BADGE_LABELS[tool.type];

  // Derive a hover background class from the chip's color class
  const hoverBgClass = tool.type === 'genie_one' ? 'hover:bg-sky-200'
    : tool.type === 'gateway_mcp' ? 'hover:bg-violet-200'
    : tool.type === 'genie' ? 'hover:bg-blue-200'
    : tool.type === 'mcp' ? 'hover:bg-green-200'
    : tool.type === 'vector_index' ? 'hover:bg-indigo-200'
    : tool.type === 'model_endpoint' ? 'hover:bg-amber-200'
    : 'hover:bg-teal-200';

  const handleOpenGenieLink = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!sessionId || !spaceId) return;
    try {
      const link = await api.getGenieLink(sessionId, spaceId);
      if (link.url) {
        window.open(link.url, '_blank');
      }
    } catch (error) {
      console.error('Failed to get Genie link:', error);
    }
  };

  return (
    <span
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium ${colorClasses}`}
      title={
        tool.type === 'genie_one' && legacyDeck ? 'Genie One works in agent mode only'
          : droppedOnAgentDeck ? 'Not used in agent mode'
          : undefined
      }
    >
      <span className="uppercase text-[10px] font-bold opacity-70 mr-0.5">{badgeLabel}</span>
      {onEdit ? (
        <button
          onClick={onEdit}
          className="hover:underline cursor-pointer"
          data-testid="tool-chip-label"
        >
          {label}
        </button>
      ) : (
        <span>{label}</span>
      )}
      {tool.type === 'genie_one' && legacyDeck && (
        <span className="text-gray-500 font-normal">{' · agent mode only'}</span>
      )}
      {tool.type === 'mcp' && (
        <span className="text-gray-500 font-normal">{` · ${MCP_AGENT_LABELS[tool.agent ?? 'data_analyst']}`}</span>
      )}
      {droppedOnAgentDeck && (
        <span className="text-gray-500 font-normal">{' · not used in agent mode'}</span>
      )}
      {tool.type === 'gateway_mcp' && (
        <GatewayChipStatus tool={tool} legacyDeck={legacyDeck} />
      )}
      {conversationId && (
        <button
          onClick={handleOpenGenieLink}
          className={`p-0.5 rounded-full ${hoverBgClass} transition-colors`}
          aria-label={`View source data for ${label}`}
          title="View source data in Genie"
        >
          <ExternalLink size={10} />
        </button>
      )}
      <button
        onClick={(e) => { e.stopPropagation(); onRemove(); }}
        className={`ml-0.5 p-0.5 rounded-full ${hoverBgClass} transition-colors`}
        aria-label={`Remove ${label}`}
      >
        <X size={12} />
      </button>
    </span>
  );
};

/**
 * The identity of the tool an edit panel or add panel is showing. Each panel is keyed on it,
 * so switching to another tool remounts the panel and re-reads its initial state (description,
 * agent, display name). Without it a switch would save the first tool's state onto the second.
 */
const editPanelKey = (tool: MCPTool | VectorIndexTool | ModelEndpointTool | AgentBricksTool): string =>
  tool.type === 'mcp' ? `mcp:${tool.connection_name}`
    : tool.type === 'vector_index' ? `vector_index:${tool.endpoint_name}:${tool.index_name}`
    : `${tool.type}:${tool.endpoint_name}`;

const previewPanelKey = (preview: ToolPreviewData): string =>
  preview.toolType === 'mcp' ? `mcp:${preview.connectionName}`
    : preview.toolType === 'vector_index' ? `vector_index:${preview.endpointName}:${preview.indexName}`
    : `${preview.toolType}:${preview.endpointName}`;

/**
 * Generic edit panel for non-Genie tool types.
 * Shows read-only tool identity fields and an editable description.
 */
const ToolEditPanel: React.FC<{
  tool: MCPTool | VectorIndexTool | ModelEndpointTool | AgentBricksTool;
  onSave: (tool: MCPTool | VectorIndexTool | ModelEndpointTool | AgentBricksTool) => void;
  onCancel: () => void;
}> = ({ tool, onSave, onCancel }) => {
  const [description, setDescription] = useState(tool.description ?? '');
  const [agent, setAgent] = useState<McpAgentName>(tool.type === 'mcp' ? tool.agent ?? 'data_analyst' : 'data_analyst');

  // Vector Index column editing
  const [availableColumns, setAvailableColumns] = useState<Array<{ name: string; type?: string }>>([]);
  const [selectedColumns, setSelectedColumns] = useState<Set<string>>(
    tool.type === 'vector_index' && tool.columns ? new Set(tool.columns) : new Set(),
  );
  const [loadingColumns, setLoadingColumns] = useState(false);

  // Fetch columns for vector index tools on mount
  useEffect(() => {
    if (tool.type !== 'vector_index') return;
    setLoadingColumns(true);
    api.discoverVectorColumns(tool.endpoint_name, tool.index_name)
      .then(result => {
        if (result.columns && result.columns.length > 0) {
          setAvailableColumns(result.columns);
          // If no columns were previously selected (all), select all
          if (!tool.columns || tool.columns.length === 0) {
            setSelectedColumns(new Set(result.columns.map(c => c.name)));
          }
        }
      })
      .catch(() => {})
      .finally(() => setLoadingColumns(false));
  }, [tool]);

  const toggleColumn = (colName: string) => {
    setSelectedColumns(prev => {
      const next = new Set(prev);
      if (next.has(colName)) next.delete(colName);
      else next.add(colName);
      return next;
    });
  };

  const colorClasses = TOOL_TYPE_COLORS[tool.type];
  const badgeLabel = TOOL_TYPE_BADGE_LABELS[tool.type];

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.stopPropagation();
      onCancel();
    }
  };

  const handleSave = () => {
    if (tool.type === 'vector_index') {
      const allSelected = availableColumns.length > 0 && selectedColumns.size === availableColumns.length;
      onSave({
        ...tool,
        description,
        columns: allSelected ? undefined : Array.from(selectedColumns),
      } as VectorIndexTool);
    } else if (tool.type === 'mcp') {
      onSave({ ...tool, description, agent });
    } else {
      onSave({ ...tool, description });
    }
  };

  // Build read-only info rows based on tool type
  const infoRows: { label: string; value: string }[] = [];
  if (tool.type === 'mcp') {
    infoRows.push({ label: 'Connection', value: tool.connection_name });
  } else if (tool.type === 'vector_index') {
    infoRows.push({ label: 'Endpoint', value: tool.endpoint_name });
    infoRows.push({ label: 'Index', value: tool.index_name });
  } else if (tool.type === 'model_endpoint') {
    infoRows.push({ label: 'Endpoint', value: tool.endpoint_name });
    if (tool.endpoint_type) infoRows.push({ label: 'Type', value: tool.endpoint_type });
  } else if (tool.type === 'agent_bricks') {
    infoRows.push({ label: 'Endpoint', value: tool.endpoint_name });
  }

  const toolName = tool.type === 'mcp' ? tool.server_name : tool.endpoint_name;

  return (
    <div
      data-testid="tool-edit-panel"
      className="border rounded bg-gray-50 p-4"
      onKeyDown={handleKeyDown}
    >
      {/* Header */}
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <span className={`uppercase text-[10px] font-bold px-1.5 py-0.5 rounded ${colorClasses}`}>
            {badgeLabel}
          </span>
          <span className="font-semibold text-sm">{toolName}</span>
        </div>
        <button
          onClick={onCancel}
          className="text-gray-400 hover:text-gray-600"
          aria-label="Close"
        >
          <X size={16} />
        </button>
      </div>

      {/* Read-only identity fields */}
      {infoRows.map(({ label, value }) => (
        <div key={label} className="mb-3">
          <label className="block text-sm text-gray-500 mb-1">{label}</label>
          <div className="font-mono text-sm text-gray-700">{value}</div>
        </div>
      ))}

      {tool.type === 'mcp' && <McpAgentChoice value={agent} onChange={setAgent} />}

      {/* Vector Index: column checkboxes */}
      {tool.type === 'vector_index' && (
        <div className="mb-3">
          <p className="text-sm text-gray-500 mb-1.5">Select columns to include:</p>
          {loadingColumns ? (
            <div className="flex items-center gap-2 py-2 text-sm text-gray-400">
              <Loader2 size={14} className="animate-spin" /> Loading columns...
            </div>
          ) : availableColumns.length > 0 ? (
            <div className="max-h-40 overflow-y-auto border border-gray-200 rounded p-2">
              {availableColumns.map(col => (
                <label
                  key={col.name}
                  className="flex items-center gap-2 py-0.5 text-sm text-gray-700 cursor-pointer hover:bg-gray-50 rounded px-1"
                >
                  <input
                    type="checkbox"
                    checked={selectedColumns.has(col.name)}
                    onChange={() => toggleColumn(col.name)}
                    className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                  />
                  <span>{col.name}</span>
                  {col.type && <span className="text-xs text-gray-400 ml-auto">{col.type}</span>}
                </label>
              ))}
            </div>
          ) : (
            <p className="text-xs text-gray-400 py-1">
              {tool.columns && tool.columns.length > 0
                ? `Selected: ${tool.columns.join(', ')}`
                : 'All columns (default)'}
            </p>
          )}
        </div>
      )}

      {/* Editable description */}
      <div className="mb-4">
        <div className="flex items-baseline justify-between mb-1">
          <label className="text-sm text-gray-500">Description</label>
          <span className="text-xs text-gray-400">
            Used by the agent to decide when to use this tool
          </span>
        </div>
        <textarea
          autoFocus
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Describe when the agent should use this tool..."
          className="w-full border rounded px-3 py-2 text-sm resize-y min-h-[80px] focus:outline-none focus:ring-2 focus:ring-blue-400"
        />
      </div>

      {/* Buttons */}
      <div className="flex items-center justify-end gap-2">
        <button
          onClick={onCancel}
          className="px-3 py-1.5 text-sm text-gray-600 hover:text-gray-800"
        >
          Cancel
        </button>
        <button
          onClick={handleSave}
          className="px-3 py-1.5 text-sm bg-blue-500 text-white rounded hover:bg-blue-600"
        >
          Save
        </button>
      </div>
    </div>
  );
};

/** Simple dialog for entering a profile name when saving. */
export const SaveProfileDialog: React.FC<{
  isOpen: boolean;
  onClose: () => void;
  onSave: (name: string, description?: string) => void;
  saving: boolean;
}> = ({ isOpen, onClose, onSave, saving }) => {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black bg-opacity-50" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Save as Profile"
        className="relative bg-white rounded-lg shadow-xl w-full max-w-sm mx-4 p-5"
      >
        <h3 className="text-sm font-semibold text-gray-900 mb-3">Save as Profile</h3>
        <input
          type="text"
          placeholder="Profile name"
          value={name}
          onChange={e => setName(e.target.value)}
          className="w-full px-3 py-2 border border-gray-300 rounded text-sm focus:outline-none focus:ring-1 focus:ring-blue-500 mb-2"
          autoFocus
        />
        <input
          type="text"
          placeholder="Description (optional)"
          value={description}
          onChange={e => setDescription(e.target.value)}
          className="w-full px-3 py-2 border border-gray-300 rounded text-sm focus:outline-none focus:ring-1 focus:ring-blue-500 mb-4"
        />
        <div className="flex justify-end gap-2">
          <button
            onClick={onClose}
            disabled={saving}
            className="px-3 py-1.5 text-sm text-gray-600 hover:text-gray-800 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => onSave(name.trim(), description.trim() || undefined)}
            disabled={saving || !name.trim()}
            className="px-3 py-1.5 text-sm bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            {saving ? 'Saving...' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  );
};

/** Simple dialog for choosing a profile to load. */
export const LoadProfileDialog: React.FC<{
  isOpen: boolean;
  onClose: () => void;
  onLoad: (profileId: number) => void;
}> = ({ isOpen, onClose, onLoad }) => {
  const [profiles, setProfiles] = useState<ProfileSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const userDefaultProfileId = useMemo(() => {
    const stored = localStorage.getItem('userDefaultProfileId');
    return stored ? Number(stored) : null;
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    setLoading(true);
    setError(null);
    api.listProfiles()
      .then(setProfiles)
      .catch(err => setError(err instanceof Error ? err.message : 'Failed to load profiles'))
      .finally(() => setLoading(false));
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black bg-opacity-50" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Load Profile"
        className="relative bg-white rounded-lg shadow-xl w-full max-w-sm mx-4 p-5"
      >
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-gray-900">Load Profile</h3>
          <button onClick={onClose} className="p-0.5 text-gray-400 hover:text-gray-600">
            <X size={14} />
          </button>
        </div>

        {loading && (
          <div className="flex items-center justify-center py-6 text-gray-500 text-sm gap-2">
            <Loader2 size={16} className="animate-spin" />
            Loading profiles...
          </div>
        )}

        {error && (
          <p className="text-sm text-red-600 py-4 text-center">{error}</p>
        )}

        {!loading && !error && profiles.length === 0 && (
          <p className="text-sm text-gray-500 py-4 text-center">No profiles available.</p>
        )}

        {!loading && !error && (
          <div className="max-h-56 overflow-y-auto space-y-1">
            {profiles.map(p => (
              <button
                key={p.id}
                onClick={() => {
                  onLoad(p.id);
                  onClose();
                }}
                className="w-full text-left px-3 py-2 rounded text-sm hover:bg-gray-100 transition-colors"
              >
                <div className="flex items-center gap-2">
                  <span className="font-medium text-gray-800">{p.name}</span>
                  {(userDefaultProfileId != null ? p.id === userDefaultProfileId : p.is_default) && (
                    <span className="text-[10px] uppercase text-amber-700 bg-amber-500/10 border border-amber-200 rounded px-1">default</span>
                  )}
                </div>
                {p.description && (
                  <p className="text-xs text-gray-500 mt-0.5 line-clamp-1">{p.description}</p>
                )}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Main Component
// ---------------------------------------------------------------------------

const HTMLIT_SWITCH_TITLE = 'Start a new deck to switch between html-it and Tellr slides.';
const HTMLIT_NEEDS_AGENT_TITLE = 'html-it decks run on Agent mode.';

interface AgentConfigBarProps {
  /** The slides read carries an `htmlit` block: this deck is an html-it deck. */
  htmlitDeck?: boolean;
  /** The deck holds at least one Tellr slide. */
  deckHasSlides?: boolean;
}

export const AgentConfigBar: React.FC<AgentConfigBarProps> = ({
  htmlitDeck = false,
  deckHasSlides = false,
}) => {
  const {
    agentConfig,
    addTool,
    removeTool,
    updateTool,
    updateToolEntry,
    setStyle,
    setDesignSystem,
    setTemplate,
    setDeckPrompt,
    saveAsProfile,
    loadProfile,
  } = useAgentConfig();
  const { sessionId, storedDeckMode, selectedDeckMode } = useSession();
  // The backend decides; the bar only explains. Legacy wins over the slides-deck reason.
  const legacyDeck = (storedDeckMode ?? selectedDeckMode) === 'legacy';
  const htmlitEntryTitle = legacyDeck
    ? HTMLIT_NEEDS_AGENT_TITLE
    : deckHasSlides && !htmlitDeck
      ? HTMLIT_SWITCH_TITLE
      : undefined;
  const tellrLockTitle = htmlitDeck ? HTMLIT_SWITCH_TITLE : undefined;

  // Expanded / collapsed state
  const [expanded, setExpanded] = useState(false);

  // Detail panel state
  const [detailTool, setDetailTool] = useState<GenieTool | AvailableTool | null>(null);
  const [detailMode, setDetailMode] = useState<'add' | 'edit'>('add');
  // For non-Genie tool editing
  const [editingNonGenieTool, setEditingNonGenieTool] = useState<MCPTool | VectorIndexTool | ModelEndpointTool | AgentBricksTool | null>(null);
  // For non-Genie tool add (full-width detail panel)
  const [toolPreview, setToolPreview] = useState<ToolPreviewData | null>(null);

  // Save / Load dialogs
  const [saveDialogOpen, setSaveDialogOpen] = useState(false);
  const [loadDialogOpen, setLoadDialogOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  // Slide styles, design systems and deck prompts for selectors
  const [slideStyles, setSlideStyles] = useState<SlideStyle[]>([]);
  const [designSystems, setDesignSystems] = useState<DesignSystemSummary[]>([]);
  const [deckPrompts, setDeckPrompts] = useState<DeckPrompt[]>([]);
  const [stylesLoading, setStylesLoading] = useState(false);
  const [designSystemsLoading, setDesignSystemsLoading] = useState(false);
  const [promptsLoading, setPromptsLoading] = useState(false);

  // Templates of the SELECTED design system (dependent selector)
  const [templates, setTemplates] = useState<DesignSystemTemplate[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);

  // Picker polish: filter the design-system options by name; keep the
  // selected system's option visible even when it doesn't match the filter.
  const [designSystemFilter, setDesignSystemFilter] = useState('');
  const normalizedFilter = designSystemFilter.trim().toLowerCase();
  const filteredDesignSystems = normalizedFilter
    ? designSystems.filter(
        (d) =>
          d.name.toLowerCase().includes(normalizedFilter) ||
          d.id === agentConfig.design_system_id,
      )
    : designSystems;
  // The html-it entry (identified by deck_kind only) is listed first; the rest keep server order.
  const orderedDesignSystems = [
    ...filteredDesignSystems.filter((d) => d.deck_kind === 'htmlit'),
    ...filteredDesignSystems.filter((d) => d.deck_kind !== 'htmlit'),
  ];
  const selectedDesignSystem =
    agentConfig.design_system_id != null
      ? designSystems.find((d) => d.id === agentConfig.design_system_id) ?? null
      : null;

  // Fetch style/design-system/prompt options eagerly so the collapsed summary can show names
  useEffect(() => {
    let cancelled = false;

    setStylesLoading(true);
    configApi.listSlideStyles()
      .then(res => { if (!cancelled) setSlideStyles(res.styles); })
      .catch(err => console.error('Failed to load slide styles:', err))
      .finally(() => { if (!cancelled) setStylesLoading(false); });

    setDesignSystemsLoading(true);
    configApi.listDesignSystems()
      .then(res => { if (!cancelled) setDesignSystems(res.design_systems); })
      .catch(err => console.error('Failed to load design systems:', err))
      .finally(() => { if (!cancelled) setDesignSystemsLoading(false); });

    setPromptsLoading(true);
    configApi.listDeckPrompts()
      .then(res => { if (!cancelled) setDeckPrompts(res.prompts); })
      .catch(err => console.error('Failed to load deck prompts:', err))
      .finally(() => { if (!cancelled) setPromptsLoading(false); });

    return () => { cancelled = true; };
  }, []);

  // Fetch the selected design system's templates for the dependent selector.
  useEffect(() => {
    const dsId = agentConfig.design_system_id;
    if (dsId == null) {
      setTemplates([]);
      return;
    }
    let cancelled = false;
    setTemplatesLoading(true);
    configApi.listDesignSystemTemplates(dsId)
      .then(res => { if (!cancelled) setTemplates(res.templates); })
      .catch(err => {
        console.error('Failed to load design system templates:', err);
        if (!cancelled) setTemplates([]);
      })
      .finally(() => { if (!cancelled) setTemplatesLoading(false); });

    return () => { cancelled = true; };
  }, [agentConfig.design_system_id]);

  // Handlers
  const handleSaveProfile = useCallback(async (name: string, description?: string) => {
    setSaving(true);
    try {
      await saveAsProfile(name, description);
      setSaveDialogOpen(false);
    } catch {
      // Toast is shown by the context
    } finally {
      setSaving(false);
    }
  }, [saveAsProfile]);

  const handleLoadProfile = useCallback(async (profileId: number) => {
    await loadProfile(profileId);
  }, [loadProfile]);

  const handleStyleChange = useCallback(async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const value = e.target.value;
    await setStyle(value === '' ? null : Number(value));
  }, [setStyle]);

  const handleDesignSystemChange = useCallback(async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const value = e.target.value;
    await setDesignSystem(value === '' ? null : Number(value));
  }, [setDesignSystem]);

  const handleTemplateChange = useCallback(async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const value = e.target.value;
    await setTemplate(value === '' ? null : Number(value));
  }, [setTemplate]);

  const handleDeckPromptChange = useCallback(async (e: React.ChangeEvent<HTMLSelectElement>) => {
    const value = e.target.value;
    await setDeckPrompt(value === '' ? null : Number(value));
  }, [setDeckPrompt]);

  // Detail panel handlers
  const handlePreview = useCallback((tool: AvailableTool) => {
    setDetailTool(tool);
    setDetailMode('add');
    setToolPreview(null);
  }, []);

  const handleToolPreview = useCallback((preview: ToolPreviewData) => {
    setToolPreview(preview);
    setDetailTool(null);
    setEditingNonGenieTool(null);
  }, []);

  const handleEditChip = useCallback((tool: ToolEntry) => {
    if (tool.type === 'genie_one' || tool.type === 'gateway_mcp') {
      return;
    }
    if (tool.type === 'genie') {
      setDetailTool(tool);
      setDetailMode('edit');
      setEditingNonGenieTool(null);
    } else {
      setEditingNonGenieTool(tool);
      setDetailTool(null);
    }
  }, []);

  const handleDetailSave = useCallback(async (tool: GenieTool) => {
    try {
      if (detailMode === 'add') {
        await addTool(tool);
      } else {
        await updateTool(tool.space_id, { description: tool.description });
      }
      setDetailTool(null);
    } catch {
      // Panel stays open on failure; toast shown by context
    }
  }, [detailMode, addTool, updateTool]);

  const handleDetailCancel = useCallback(() => {
    setDetailTool(null);
    setEditingNonGenieTool(null);
    setToolPreview(null);
  }, []);

  const handleNonGenieToolSave = useCallback(async (tool: MCPTool | VectorIndexTool | ModelEndpointTool | AgentBricksTool) => {
    try {
      await updateToolEntry(tool);
      setEditingNonGenieTool(null);
    } catch {
      // Panel stays open on failure; toast shown by context
    }
  }, [updateToolEntry]);

  const handleToolPreviewSave = useCallback(async (tool: ToolEntry) => {
    try {
      await addTool(tool);
      setToolPreview(null);
    } catch {
      // Panel stays open on failure; toast shown by context
    }
  }, [addTool]);

  // Summary line for collapsed state
  const toolCount = agentConfig.tools.length;
  const selectedStyleName = slideStyles.find(s => s.id === agentConfig.slide_style_id)?.name;
  const selectedDesignSystemName = designSystems.find(d => d.id === agentConfig.design_system_id)?.name;
  const selectedPromptName = deckPrompts.find(p => p.id === agentConfig.deck_prompt_id)?.name;

  return (
    <div
      className="border border-gray-200 rounded-lg bg-gray-50 text-sm"
      data-testid="agent-config-bar"
    >
      {/* Collapsed header / toggle */}
      <button
        onClick={() => setExpanded(prev => !prev)}
        className="w-full flex items-center justify-between px-3 py-2 text-gray-600 hover:text-gray-800 transition-colors"
        data-testid="agent-config-toggle"
        data-tour="agent-config-toggle"
      >
        <span className="font-medium text-xs text-gray-500 uppercase tracking-wide">
          Agent Config
          {!expanded && toolCount > 0 && (
            <span className="ml-2 normal-case tracking-normal text-gray-400">
              {toolCount} tool{toolCount !== 1 ? 's' : ''}
              {selectedDesignSystemName && ` / ${selectedDesignSystemName}`}
              {selectedStyleName && ` / ${selectedStyleName}`}
              {selectedPromptName && ` / ${selectedPromptName}`}
            </span>
          )}
        </span>
        {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
      </button>

      {/* Expanded content */}
      {expanded && (
        <div className="px-3 pb-3 space-y-3 border-t border-gray-200 pt-3">
          {/* Detail panel (shown above tools row when active) */}
          {detailTool && (
            <GenieDetailPanel
              tool={detailTool}
              mode={detailMode}
              onSave={handleDetailSave}
              onCancel={handleDetailCancel}
            />
          )}
          {editingNonGenieTool && (
            <ToolEditPanel
              key={editPanelKey(editingNonGenieTool)}
              tool={editingNonGenieTool}
              onSave={handleNonGenieToolSave}
              onCancel={handleDetailCancel}
            />
          )}
          {toolPreview && (
            <ToolDetailPanel
              key={previewPanelKey(toolPreview)}
              preview={toolPreview}
              mode="add"
              onSave={handleToolPreviewSave}
              onCancel={handleDetailCancel}
            />
          )}

          {/* Tools row */}
          <div data-tour="agent-tools">
            <label className="block text-xs font-medium text-gray-500 mb-1">Tools</label>
            <div className="flex flex-wrap items-center gap-1.5 relative">
              {agentConfig.tools.map((tool, idx) => (
                <ToolChip
                  key={`${tool.type}-${'space_id' in tool ? tool.space_id : 'connection_name' in tool ? tool.connection_name : 'endpoint_name' in tool ? tool.endpoint_name : idx}-${idx}`}
                  tool={tool}
                  onRemove={() => removeTool(tool)}
                  onEdit={tool.type === 'genie_one' || tool.type === 'gateway_mcp' ? undefined : () => handleEditChip(tool)}
                  sessionId={sessionId}
                />
              ))}
              <ToolPicker
                onSelect={addTool}
                onPreview={handlePreview}
                onToolPreview={handleToolPreview}
                existingTools={agentConfig.tools}
              />
            </div>
          </div>

          {/* Selectors row */}
          <div className="flex flex-wrap gap-3" data-tour="agent-selectors">
            {/* Design system selector — takes precedence over slide style when set */}
            <div className="flex-1 min-w-[140px]" data-tour="agent-design-system-selector">
              <label className="block text-xs font-medium text-gray-500 mb-1">Design System</label>
              {designSystems.length > 5 && (
                <input
                  type="search"
                  value={designSystemFilter}
                  onChange={(e) => setDesignSystemFilter(e.target.value)}
                  placeholder="Search design systems…"
                  aria-label="Search design systems"
                  data-testid="design-system-search"
                  className="mb-1 w-full px-2 py-1 border border-gray-300 rounded text-xs bg-white focus:outline-none focus:ring-1 focus:ring-blue-500"
                />
              )}
              <select
                value={agentConfig.design_system_id ?? ''}
                onChange={handleDesignSystemChange}
                disabled={designSystemsLoading}
                className="w-full px-2 py-1.5 border border-gray-300 rounded text-sm bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
                data-testid="design-system-selector"
              >
                <option value="" disabled={htmlitDeck} title={tellrLockTitle}>
                  {designSystemsLoading ? 'Loading design systems…' : 'Tellr slides'}
                </option>
                {orderedDesignSystems.map(d => {
                  const isHtmlit = d.deck_kind === 'htmlit';
                  const title = isHtmlit ? htmlitEntryTitle : tellrLockTitle;
                  return (
                    <option
                      key={d.id}
                      value={d.id}
                      disabled={title !== undefined}
                      title={title}
                    >
                      {d.name}
                    </option>
                  );
                })}
              </select>
              {!designSystemsLoading && designSystems.length === 0 && (
                <p className="mt-1 text-[11px] text-gray-400">
                  No design systems yet — upload one in Settings.
                </p>
              )}
              {selectedDesignSystem && (
                <p className="mt-1 text-[11px] text-gray-400" data-testid="design-system-subtitle">
                  {[
                    selectedDesignSystem.font_families?.length
                      ? selectedDesignSystem.font_families.join(', ')
                      : null,
                    `${selectedDesignSystem.template_count} template${selectedDesignSystem.template_count === 1 ? '' : 's'}`,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
              )}
              {/* A design system and a slide style are mutually exclusive: picking
                  either clears the other (AgentConfigContext.setStyle /
                  setDesignSystem), so the old "design system takes precedence"
                  hint is unreachable by selection. It is kept ONLY for a legacy
                  stored config that still holds both, where it explains which
                  one is actually in effect. */}
              {agentConfig.design_system_id != null && agentConfig.slide_style_id != null && (
                <p className="mt-1 text-[11px] text-gray-400" data-testid="style-precedence-note">
                  Design system takes precedence over slide style.
                </p>
              )}
            </div>

            {/* Template selector — dependent on the selected design system;
                hidden when no design system is selected or it has no templates */}
            {agentConfig.design_system_id != null && (templatesLoading || templates.length > 0) && (
              <div className="flex-1 min-w-[140px]" data-tour="agent-template-selector">
                <label className="block text-xs font-medium text-gray-500 mb-1">Template</label>
                <select
                  value={agentConfig.template_id ?? ''}
                  onChange={handleTemplateChange}
                  disabled={templatesLoading}
                  className="w-full px-2 py-1.5 border border-gray-300 rounded text-sm bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
                  data-testid="template-selector"
                >
                  <option value="">{templatesLoading ? 'Loading templates…' : 'None'}</option>
                  {templates.map(t => (
                    <option key={t.id} value={t.id}>{t.name}</option>
                  ))}
                </select>
              </div>
            )}

            {/* Style selector */}
            <div className="flex-1 min-w-[140px]" data-tour="agent-style-selector">
              <label className="block text-xs font-medium text-gray-500 mb-1">Slide Style</label>
              <select
                value={agentConfig.slide_style_id ?? ''}
                onChange={handleStyleChange}
                disabled={stylesLoading}
                className="w-full px-2 py-1.5 border border-gray-300 rounded text-sm bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
                data-testid="style-selector"
              >
                <option value="" disabled={htmlitDeck} title={tellrLockTitle}>None (default)</option>
                {slideStyles.map(s => (
                  <option key={s.id} value={s.id} disabled={htmlitDeck} title={tellrLockTitle}>{s.name}</option>
                ))}
              </select>

              {/* Visual preview of the SETTLED slide-style selection. Shown only
                  when a slide style is active AND no design system is selected
                  (they are mutually exclusive; a design system carries its own
                  template previews). Fetches after the selection commits and
                  cancels on change (handled inside the thumbnail hook). */}
              {agentConfig.slide_style_id != null &&
                agentConfig.design_system_id == null && (
                  <SlideStylePreviewThumbnail
                    key={agentConfig.slide_style_id}
                    styleId={agentConfig.slide_style_id}
                    name={selectedStyleName ?? 'Slide style'}
                    enabled
                    className="mt-2"
                  />
                )}
            </div>

            {/* Deck prompt selector */}
            <div className="flex-1 min-w-[140px]" data-tour="agent-prompt-selector">
              <label className="block text-xs font-medium text-gray-500 mb-1">Deck Prompt</label>
              <select
                value={agentConfig.deck_prompt_id ?? ''}
                onChange={handleDeckPromptChange}
                disabled={promptsLoading}
                className="w-full px-2 py-1.5 border border-gray-300 rounded text-sm bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
                data-testid="deck-prompt-selector"
              >
                <option value="">None (default)</option>
                {deckPrompts.map(p => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
              <p className="mt-1 text-xs text-gray-500" data-testid="deck-prompt-note">
                Not used on Agent decks yet. html-it decks ignore it.
              </p>
            </div>
          </div>

          {/* Profile actions row */}
          <div className="flex items-center gap-2 pt-1" data-tour="agent-profile-actions">
            <button
              onClick={() => setSaveDialogOpen(true)}
              className="inline-flex items-center gap-1 px-2 py-1 text-xs text-gray-600 hover:text-gray-800 border border-gray-300 rounded hover:bg-gray-100 transition-colors"
              title="Save current config as a profile"
              data-testid="save-profile-button"
            >
              <Save size={12} />
              Save as Profile
            </button>
            <button
              onClick={() => setLoadDialogOpen(true)}
              className="inline-flex items-center gap-1 px-2 py-1 text-xs text-gray-600 hover:text-gray-800 border border-gray-300 rounded hover:bg-gray-100 transition-colors"
              data-testid="load-profile-button"
            >
              <FolderOpen size={12} />
              Load Profile
            </button>
          </div>
        </div>
      )}

      {/* Dialogs */}
      <SaveProfileDialog
        isOpen={saveDialogOpen}
        onClose={() => setSaveDialogOpen(false)}
        onSave={handleSaveProfile}
        saving={saving}
      />
      <LoadProfileDialog
        isOpen={loadDialogOpen}
        onClose={() => setLoadDialogOpen(false)}
        onLoad={handleLoadProfile}
      />
    </div>
  );
};
