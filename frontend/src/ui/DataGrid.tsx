// Closewise's grid (Stage 14): every grid of records is AG Grid Community with one theme, sorting and filtering, and an
// accessible name. It loads with the pages that use it, not with the shell.

import { useComputedColorScheme } from "@mantine/core";
import {
  CellStyleModule,
  ClientSideRowModelModule,
  colorSchemeDark,
  colorSchemeLight,
  DateFilterModule,
  ModuleRegistry,
  NumberFilterModule,
  TextFilterModule,
  themeQuartz,
  ValidationModule,
  type ColDef,
  type GetRowIdParams,
  type RowClickedEvent,
} from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";
import { useEffect, useMemo, useRef } from "react";

import { styleNonce } from "../app/nonce";

// Only the grid's features the screens use, not all of AG Grid Community: the rows held in the browser, sorting and
// resizing (in the core), the column filters, and cell classes (right-aligned amounts). In development, AG Grid's
// validation names any feature a screen asks for whose module isn't registered here.
ModuleRegistry.registerModules([
  ClientSideRowModelModule,
  CellStyleModule,
  TextFilterModule,
  NumberFilterModule,
  DateFilterModule,
  ...(import.meta.env.DEV ? [ValidationModule] : []),
]);

const base = themeQuartz.withParams({
  fontFamily: "inherit",
  fontSize: 14,
  headerFontSize: 13,
  headerFontWeight: 600,
  rowHeight: 44,
  headerHeight: 42,
  wrapperBorderRadius: 10,
  borderRadius: 6,
  spacing: 6,
  cellHorizontalPadding: 14,
  accentColor: "#0b6e66",
});

const LIGHT = base.withPart(colorSchemeLight).withParams({
  backgroundColor: "#ffffff",
  headerBackgroundColor: "#f6f8fa",
  borderColor: "#e3e7ec",
  rowHoverColor: "#eef7f6",
  foregroundColor: "#1f2a37",
  headerTextColor: "#4b5868",
});

const DARK = base.withPart(colorSchemeDark).withParams({
  backgroundColor: "#1b2127",
  headerBackgroundColor: "#20272e",
  borderColor: "#2e363f",
  rowHoverColor: "#1f2f2e",
  foregroundColor: "#e6eaee",
  headerTextColor: "#aab4bf",
});

export type GridColumn<T> = ColDef<T>;

export function DataGrid<T>({
  rows,
  columns,
  label,
  rowId,
  onRowClicked,
  height,
}: {
  rows: T[];
  columns: GridColumn<T>[];
  /** The grid's accessible name (and the name tests find it by). */
  label: string;
  rowId: (row: T) => string;
  onRowClicked?: (row: T) => void;
  /** A fixed height in pixels for long lists; without it the grid grows to its rows (a page of a paged list). */
  height?: number;
}) {
  const scheme = useComputedColorScheme("light");
  const wrapper = useRef<HTMLDivElement>(null);
  const defaultColDef = useMemo<ColDef<T>>(
    () => ({ sortable: true, resizable: true, filter: true, suppressHeaderMenuButton: false, minWidth: 90 }),
    [],
  );
  useEffect(() => {
    const grid = wrapper.current?.querySelector('[role="treegrid"], [role="grid"]');
    grid?.setAttribute("aria-label", label);
  });
  return (
    <div ref={wrapper} style={height === undefined ? undefined : { height }} data-testid={`grid-${label}`}>
      <AgGridReact<T>
        theme={scheme === "dark" ? DARK : LIGHT}
        {...(styleNonce === undefined ? {} : { styleNonce })}
        rowData={rows}
        columnDefs={columns}
        defaultColDef={defaultColDef}
        getRowId={(params: GetRowIdParams<T>) => rowId(params.data)}
        domLayout={height === undefined ? "autoHeight" : "normal"}
        enableCellTextSelection
        ensureDomOrder
        suppressDragLeaveHidesColumns
        onRowClicked={
          onRowClicked === undefined
            ? undefined
            : (event: RowClickedEvent<T>) => {
                if (event.data !== undefined) onRowClicked(event.data);
              }
        }
        onGridReady={() => {
          const grid = wrapper.current?.querySelector('[role="treegrid"], [role="grid"]');
          grid?.setAttribute("aria-label", label);
        }}
      />
    </div>
  );
}
