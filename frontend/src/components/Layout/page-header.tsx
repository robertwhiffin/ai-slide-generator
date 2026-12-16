// @ts-nocheck
import { useState, useRef, useEffect, type ReactNode } from "react"
import { Save, Download, Play, Share2, Link, ChevronDown, FileDown, FileText, Presentation, Code, CopyPlus } from "lucide-react"
import { Button } from "@/ui/button"
import { SidebarTrigger } from "@/ui/sidebar"
import { Separator } from "@/ui/separator"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/ui/dropdown-menu"

interface PageHeaderProps {
  title: string
  subtitle?: ReactNode
  onSave?: () => void
  onShare?: () => void
  onCopyLink?: () => void
  onDuplicate?: () => void
  isDuplicating?: boolean
  duplicateTitle?: string
  duplicateHint?: string
  /** Single export action (legacy); ignored if export menu items are provided */
  onExport?: () => void
  onExportPPTX?: () => void
  onExportPDF?: () => void
  onExportHTML?: () => void
  onExportGoogleSlides?: () => void
  /** Plain lines the Export menu shows instead of export actions. No caller sets it today: an html-it deck uses the
   *  same four export actions as a Tellr slides deck. */
  exportNote?: readonly string[]
  onPresent?: () => void
  onTitleChange?: (newTitle: string) => void
  savePointDropdown?: React.ReactNode
  /** Optional node rendered between the title area and the right-side action buttons */
  centerSlot?: React.ReactNode
  /** Shown next to Export button (e.g. "Capturing charts...", "Exporting to Google Slides…") */
  exportStatus?: string | null
  isGenerating?: boolean
  /** When true, only show Share (copy view link); hide Save, Export, Present */
  viewOnly?: boolean
}

export function PageHeader({
  title,
  subtitle,
  onSave,
  onShare,
  onCopyLink,
  onDuplicate,
  isDuplicating = false,
  duplicateTitle,
  duplicateHint,
  onExport,
  onExportPPTX,
  onExportPDF,
  onExportHTML,
  onExportGoogleSlides,
  exportNote,
  onPresent,
  onTitleChange,
  savePointDropdown,
  centerSlot,
  exportStatus,
  isGenerating = false,
  viewOnly = false,
}: PageHeaderProps) {
  const hasExportMenu =
    !viewOnly && (exportNote || onExportPPTX || onExportPDF || onExportHTML || onExportGoogleSlides)
  const [isEditing, setIsEditing] = useState(false)
  const [editedTitle, setEditedTitle] = useState(title)
  const inputRef = useRef<HTMLInputElement>(null)

  // Update editedTitle when title prop changes
  useEffect(() => {
    setEditedTitle(title)
  }, [title])

  // Focus input when entering edit mode
  useEffect(() => {
    if (isEditing && inputRef.current) {
      inputRef.current.focus()
      inputRef.current.select()
    }
  }, [isEditing])

  const handleSave = () => {
    const trimmed = editedTitle.trim()
    if (trimmed && trimmed !== title && onTitleChange) {
      onTitleChange(trimmed)
    } else {
      setEditedTitle(title) // Reset if empty or unchanged
    }
    setIsEditing(false)
  }

  const handleCancel = () => {
    setEditedTitle(title)
    setIsEditing(false)
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      handleSave()
    } else if (e.key === 'Escape') {
      handleCancel()
    }
  }
  return (
    <header className="flex h-14 shrink-0 items-center gap-4 border-b border-border bg-card px-4">
      {/* Sidebar Toggle */}
      <SidebarTrigger className="-ml-1" />
      <Separator orientation="vertical" className="h-4" />

      {/* Left: Title row (title + Save + version) and subtitle below */}
      <div className="flex min-w-0 flex-1 flex-col gap-0" data-tour="header-title">
        <div className="flex items-center gap-2 min-w-0 leading-tight">
          {isEditing ? (
            <input
              ref={inputRef}
              type="text"
              value={editedTitle}
              onChange={(e) => setEditedTitle(e.target.value)}
              onBlur={handleSave}
              onKeyDown={handleKeyDown}
              className="min-w-0 max-w-xl py-0.5 text-sm font-medium text-foreground bg-background border border-border rounded px-2 focus:outline-none focus:ring-2 focus:ring-primary"
              disabled={isGenerating}
            />
          ) : (
            <button
              onClick={() => onTitleChange && setIsEditing(true)}
              className="min-w-0 max-w-xl truncate py-0.5 text-left text-sm font-medium leading-tight text-foreground hover:text-primary transition-colors"
              disabled={isGenerating || !onTitleChange || viewOnly}
            >
              {title}
            </button>
          )}
          {!viewOnly && onSave && (
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 shrink-0"
              onClick={onSave}
              disabled={isGenerating}
              title="Save session name"
            >
              <Save className="size-3.5" />
            </Button>
          )}
          {!viewOnly && savePointDropdown && (
            <div className="shrink-0 leading-tight">{savePointDropdown}</div>
          )}
          {/* Genie Data button — next to savepoint, in the title area */}
          {centerSlot && <div className="shrink-0">{centerSlot}</div>}
        </div>
        {subtitle && <p className="mt-px text-xs leading-none text-muted-foreground truncate">{subtitle}</p>}
      </div>

      {/* Right: Export status, Export, Share, Present, Profile */}
      <div className="flex items-center gap-2" data-tour="header-actions">
        {exportStatus && (
          <span className="text-xs text-muted-foreground whitespace-nowrap max-w-[140px] truncate" title={exportStatus}>
            {exportStatus}
          </span>
        )}
        {!viewOnly && (hasExportMenu || onExport) && (
          hasExportMenu ? (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1.5"
                  disabled={isGenerating}
                >
                  <Download className="size-3.5" />
                  Export
                  <ChevronDown className="size-3.5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {exportNote?.map((line) => (
                  <div key={line} className="max-w-xs px-2 py-1.5 text-sm text-muted-foreground">
                    {line}
                  </div>
                ))}
                {!exportNote && onExportPPTX && (
                  <DropdownMenuItem onClick={onExportPPTX} disabled={isGenerating}>
                    <FileDown className="size-3.5 mr-2" />
                    Download PPTX
                  </DropdownMenuItem>
                )}
                {!exportNote && onExportPDF && (
                  <DropdownMenuItem onClick={onExportPDF} disabled={isGenerating}>
                    <FileText className="size-3.5 mr-2" />
                    Download PDF
                  </DropdownMenuItem>
                )}
                {!exportNote && onExportHTML && (
                  <DropdownMenuItem onClick={onExportHTML} disabled={isGenerating}>
                    <Code className="size-3.5 mr-2" />
                    Save as HTML
                  </DropdownMenuItem>
                )}
                {!exportNote && onExportGoogleSlides && (
                  <DropdownMenuItem onClick={onExportGoogleSlides} disabled={isGenerating}>
                    <Presentation className="size-3.5 mr-2" />
                    Export to Google Slides
                  </DropdownMenuItem>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : (
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5"
              onClick={onExport}
              disabled={isGenerating}
            >
              <Download className="size-3.5" />
              Export
            </Button>
          )
        )}
        {onDuplicate && (
          <div className="flex items-center gap-1.5">
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5"
              onClick={onDuplicate}
              disabled={isGenerating || isDuplicating}
              title={duplicateTitle ?? 'Create a private copy in My Sessions'}
            >
              <CopyPlus className="size-3.5" />
              {isDuplicating ? 'Duplicating…' : 'Duplicate'}
            </Button>
            {duplicateHint && (
              <span className="hidden max-w-[9rem] text-[10px] leading-tight text-muted-foreground xl:inline">
                {duplicateHint}
              </span>
            )}
          </div>
        )}
        {onCopyLink && (
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            onClick={onCopyLink}
            disabled={isGenerating}
            title="Copy view link to clipboard"
          >
            <Link className="size-3.5" />
            Copy Link
          </Button>
        )}
        {onShare && (
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            onClick={onShare}
            disabled={isGenerating}
          >
            <Share2 className="size-3.5" />
            Share
          </Button>
        )}
        {!viewOnly && onPresent && (
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            onClick={onPresent}
            disabled={isGenerating}
          >
            <Play className="size-3.5" />
            Present
          </Button>
        )}

      </div>
    </header>
  )
}
