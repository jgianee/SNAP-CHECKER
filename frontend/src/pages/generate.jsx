import React, { useState, useRef, useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import styles from '../styles/generate.module.css';
import AnswerKey from './answer';
import jsPDF from 'jspdf';
import 'jspdf-autotable';
import UploadSheets from './upload';
import Results from './results';
import Layout from '../components/layout';
import Sidebar from '../components/sidebar';
import Navbar from '../components/navbar';
import {
  getAnswerSheets,
  setAnswerSheets,
  getSelectedSheetId,
  setSelectedSheetId,
  removeAnswerKey,
  removeUploads,
  getTestDirectionsHeight,
  setTestDirectionsHeight,
  removeTestDirectionsHeight,
  getSheetGenerated,
  setSheetGenerated,
  removeSheetGenerated,
  getMasterlistSection,
  setMasterlistSection,
  removeMasterlistSection
} from '../utils/localStorage';
import { removeScanResults } from '../utils/scanResultsStorage';

const NAV_TABS = [
  { key: 'generate', label: 'Generate Sheet' },
  { key: 'answer', label: 'Add Answer Key' },
  { key: 'upload', label: 'Upload Sheets' },
  { key: 'results', label: 'Results' },
];

const DEFAULT_SHEET = () => ({
  id: Date.now().toString(),
  name: 'Answer Sheet 1',
  form: {
    examType: '',
    academicTerm: '',
    subjectName: '',
    sex: '',
    testDirections: '',
    numItems: '',
    numChoices: '',
  }
});

const getInitialSheets = () => {
  const saved = getAnswerSheets();
  if (Array.isArray(saved) && saved.length > 0) return saved;
  return [];
};

const getInitialSelectedId = (sheets) => {
  const saved = getSelectedSheetId();
  if (saved && sheets.some(s => s.id === saved)) return saved;
  return sheets[0]?.id || null;
};

function GenerateSheet() {
  const location = useLocation();
  const initialData = location.state || {};
  const [activeTab, setActiveTab] = useState('generate');
  const [sheets, setSheets] = useState(getInitialSheets);
  const [selectedSheetId, setSelectedSheetId] = useState(() => getInitialSelectedId(getInitialSheets()));
  const [sheetGenerated, setSheetGeneratedState] = useState(() => {
    const initialId = getInitialSelectedId(getInitialSheets());
    return initialId ? getSheetGenerated(initialId) : false;
  });
  const [editingName, setEditingName] = useState(false);
  const [showExamDropdown, setShowExamDropdown] = useState(false);
  const [showChoicesDropdown, setShowChoicesDropdown] = useState(false);
  const examOptions = ['MIDTERM EXAMINATION', 'FINAL EXAMINATION', 'SHORT QUIZ', 'LONG QUIZ'];
  const numChoicesOptions = [
    '2 (A, B)',
    '3 (A, B, C)',
    '4 (A, B, C, D)',
    '5 (A, B, C, D, E)',
    '6 (A, B, C, D, E, F)'
  ];
  const examDropdownRef = React.useRef(null);
  const choicesDropdownRef = React.useRef(null);
  const testDirectionsRef = useRef(null);
  const masterlistFileInputRef = useRef(null);
  const [masterlistSection, setMasterlistSectionState] = useState('');
  const [masterlistFile, setMasterlistFile] = useState(null);
  const [masterlistMessage, setMasterlistMessage] = useState('');
  const [isMasterlistUploading, setIsMasterlistUploading] = useState(false);
  const [masterlistSummary, setMasterlistSummary] = useState([]);
  const [pdfGenerationStatus, setPdfGenerationStatus] = useState('');
  const [pdfGenerationError, setPdfGenerationError] = useState('');

  const apiUrl = import.meta.env.DEV ? 'http://localhost:5000/api' : 'https://snapcheck-production.up.railway.app/api';

  useEffect(() => {
    setAnswerSheets(sheets);
    setSelectedSheetId(selectedSheetId);
    if (selectedSheetId) {
      setSheetGeneratedState(getSheetGenerated(selectedSheetId));
    }
  }, [sheets, selectedSheetId]);

  useEffect(() => {
  if (sheets.length === 0 && location.state && Object.values(location.state).some(v => v)) {
    const newSheet = {
      id: location.state.id || Date.now().toString(),
      name: location.state.name || 'Answer Sheet 1',
      form: { ...location.state }
    };
    setSheets([newSheet]);
    setSelectedSheetId(newSheet.id);
    setActiveTab('generate');
  }
}, []);

  const getMinHeight = () => {
    const temp = document.createElement('textarea');
    temp.rows = 2;
    temp.style.visibility = 'hidden';
    temp.style.position = 'absolute';
    temp.style.height = 'auto';
    temp.style.padding = '0';
    temp.style.border = 'none';
    temp.style.font = 'inherit';
    document.body.appendChild(temp);
    const minHeight = temp.scrollHeight;
    document.body.removeChild(temp);
    return minHeight;
  };

  useEffect(() => {
    if (testDirectionsRef.current) {
      const savedHeight = getTestDirectionsHeight(selectedSheetId);
      if (savedHeight) {
        testDirectionsRef.current.style.height = savedHeight + 'px';
      } else {
        const minHeight = getMinHeight();
        testDirectionsRef.current.style.height = minHeight + 'px';
      }
    }
  }, []);

  useEffect(() => {
    if (activeTab === 'generate' && testDirectionsRef.current) {
      const savedHeight = getTestDirectionsHeight(selectedSheetId);
      if (savedHeight) {
        testDirectionsRef.current.style.height = savedHeight + 'px';
      } else {
        const minHeight = getMinHeight();
        testDirectionsRef.current.style.height = minHeight + 'px';
      }
    }
  }, [activeTab]);

  useEffect(() => {
    if (testDirectionsRef.current) {
      testDirectionsRef.current.style.height = 'auto';
      const minHeight = getMinHeight();
      const newHeight = Math.max(testDirectionsRef.current.scrollHeight, minHeight);
      setTestDirectionsHeight(selectedSheetId, newHeight);
    }
  }, [sheets.find(s => s.id === selectedSheetId)?.form.testDirections]);

  useEffect(() => {
    setMasterlistSectionState(getMasterlistSection(selectedSheetId));
    setMasterlistFile(null);
    setMasterlistMessage('');
  }, [selectedSheetId]);

  const fetchMasterlistSummary = async () => {
    try {
      const res = await fetch(`${apiUrl}/masterlist`);
      if (!res.ok) return;
      const payload = await res.json();
      setMasterlistSummary(Array.isArray(payload.masterlists) ? payload.masterlists : []);
    } catch (err) {
      console.error('Failed to load masterlist summary:', err);
    }
  };

  useEffect(() => {
    fetchMasterlistSummary();
  }, []);

  React.useEffect(() => {
    function handleClickOutside(event) {
      if (showExamDropdown && examDropdownRef.current && !examDropdownRef.current.contains(event.target)) {
        setShowExamDropdown(false);
      }
      if (showChoicesDropdown && choicesDropdownRef.current && !choicesDropdownRef.current.contains(event.target)) {
        setShowChoicesDropdown(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [showExamDropdown, showChoicesDropdown]);

  const handleFormChange = (e) => {
    const { name, value } = e.target;
    setSheets(sheets.map(s =>
      s.id === selectedSheetId
        ? { ...s, form: { ...s.form, [name]: value } }
        : s
    ));
    if (name === 'testDirections' && testDirectionsRef.current) {
      handleTextareaResize(e);
    }
  };

  const handleNameEdit = () => setEditingName(true);
  const handleNameBlur = () => setEditingName(false);

  const handleExamTypeSelect = (option) => {
    setSheets(sheets.map(s =>
      s.id === selectedSheetId
        ? { ...s, form: { ...s.form, examType: option } }
        : s
    ));
    setShowExamDropdown(false);
  };

  const handleNumChoicesSelect = (option) => {
    setSheets(sheets.map(s =>
      s.id === selectedSheetId
        ? { ...s, form: { ...s.form, numChoices: option.split(' ')[0] } }
        : s
    ));
    setShowChoicesDropdown(false);
  };
  const handleChoicesDropdownToggle = () => {
    setShowChoicesDropdown((v) => !v);
  };

  const handleTextareaResize = (e) => {
    const textarea = e.target;
    textarea.style.height = 'auto';
    textarea.style.height = textarea.scrollHeight + 'px';
  };

  const handleFormSubmit = (e) => {
    e.preventDefault();
    if (!sheets.find(s => s.id === selectedSheetId)?.form.examType || !sheets.find(s => s.id === selectedSheetId)?.form.subjectName || !sheets.find(s => s.id === selectedSheetId)?.form.testDirections || !sheets.find(s => s.id === selectedSheetId)?.form.numItems || !sheets.find(s => s.id === selectedSheetId)?.form.numChoices) {
      return;
    }
    setPdfGenerationError('');
    setPdfGenerationStatus('Generating PDF...');
    try {
      handleGeneratePDF();
      setPdfGenerationStatus('PDF downloaded successfully!');
      setTimeout(() => setPdfGenerationStatus(''), 3000);
      setSheetGenerated(selectedSheetId, true);
      setSheetGeneratedState(true);
    } catch (err) {
      const errorMsg = err.message || 'Failed to generate PDF. Please try again.';
      setPdfGenerationError(errorMsg);
      setPdfGenerationStatus('');
      console.error('PDF generation failed:', err);
    }
  };

  const handleGeneratePDF = () => {
    try {
    const doc = new jsPDF({ orientation: 'portrait', unit: 'pt', format: 'a4' });
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    const pageMargin = 72; // 1 inch margins for standard school paper
    const yStart = pageMargin + 12;
    const contentX = pageMargin;
    const contentWidth = pageWidth - 2 * pageMargin;
    const maxItemsPerPage = 50;
    const itemsPerColumn = 25;
    const groupGap = 32;
    const answerRowHeight = 24;
    const answerBubbleRadius = 8;
    const bubbleR = answerBubbleRadius;
    const rowH = answerRowHeight;
    const colW = 34; // wider column for larger bubbles
    const numW = 20;
    const gridTopGap = 10;
    const gridBottomGap = 10;
    const directionsGap = 14;
    const numberWidth = 18;
    const gap = 8;
    const defaultFontSize = 12;
    doc.setFont('times', 'normal');
    doc.setFontSize(defaultFontSize);

    const numItems = parseInt(sheets.find(s => s.id === selectedSheetId)?.form.numItems) || 50;
    const numChoices = parseInt(sheets.find(s => s.id === selectedSheetId)?.form.numChoices) || 4;
    const choiceLabels = ['A', 'B', 'C', 'D', 'E', 'F'].slice(0, numChoices);
    const testDirectionsText = sheets.find(s => s.id === selectedSheetId)?.form.testDirections || 'Test I: Shade the circle that correspond to the letter of your chosen answer. Any kind of erasure or overwriting will invalidate your answer.';

    function renderHeaderAndDirections(doc, y) {
      doc.setFont('times', 'bold');
      doc.setFontSize(12);
      doc.text(sheets.find(s => s.id === selectedSheetId)?.form.examType || 'EXAMINATION', pageWidth / 2, y, { align: 'center' });
      y += 18;
      doc.setFontSize(12);
      doc.text(sheets.find(s => s.id === selectedSheetId)?.form.subjectName || 'Subject Name', pageWidth / 2, y, { align: 'center' });
      y += 16;
      doc.setFont('times', 'normal');
      doc.setFontSize(defaultFontSize);
      if (sheets.find(s => s.id === selectedSheetId)?.form.academicTerm) {
        doc.text(sheets.find(s => s.id === selectedSheetId)?.form.academicTerm, pageWidth / 2, y, { align: 'center' });
        y += 22;
      } else {
      }
      const boxWidth = (contentWidth - 24) / 2;
      const fieldHeight = 20;
      doc.setFontSize(defaultFontSize);
      doc.setLineWidth(1);
      doc.rect(contentX, y, boxWidth, fieldHeight);
      doc.text('NAME:', contentX + 6, y + 14);
      doc.rect(contentX + boxWidth + 24, y, boxWidth, fieldHeight);
      doc.text('DATE:', contentX + boxWidth + 30, y + 14);
      y += fieldHeight;
      doc.rect(contentX, y, boxWidth, fieldHeight);
      doc.text('YEAR & SECTION:', contentX + 6, y + 14);
      doc.rect(contentX + boxWidth + 24, y, boxWidth, fieldHeight);
      doc.text('SCORE:', contentX + boxWidth + 30, y + 14);
      y += fieldHeight;

      // First section: student number and sex
      const studentIdBubbles = [];
      const sectionTopY = y;
      const splitX = contentX + (contentWidth * 0.68);
      const leftPadding = 8;
      const titleY = sectionTopY + 12;
      const gridTopY = sectionTopY + 22;
      const studentNumberBubbleR = 9; // make student-number bubbles similar size to answer bubbles
      const studentNumberColGap = 44; // increased gap for more breathing room
      const studentNumberRowGap = 20; // larger row gap for clearer spacing
      // center the 3 columns inside the left area (between contentX and splitX)
      const leftAreaWidth = (splitX - contentX) - leftPadding * 2;
      const numCols = 3;
      const totalColsSpan = (numCols - 1) * studentNumberColGap;
      const studentNumberStartX = contentX + leftPadding + Math.max(0, Math.round((leftAreaWidth - totalColsSpan) / 2));
      const studentNumberRowCount = 10;
      const sectionHeight = Math.max(
        108,
        (gridTopY - sectionTopY) + ((studentNumberRowCount - 1) * studentNumberRowGap) + (studentNumberBubbleR * 2) + 14
      );
      const sectionBottomY = sectionTopY + sectionHeight;

      doc.setLineWidth(1);
      doc.rect(contentX, sectionTopY, contentWidth, sectionHeight);
      doc.line(splitX, sectionTopY + fieldHeight, splitX, sectionBottomY);

      doc.setFont('times', 'bold');
      doc.setFontSize(defaultFontSize);
      doc.text('STUDENT NUMBER:', contentX + leftPadding, titleY);
      doc.text('SEX:', splitX + leftPadding, titleY);

      const studentNumberDigitLabels = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];
      for (let pos = 1; pos <= numCols; pos++) {
        const columnX = studentNumberStartX + ((pos - 1) * studentNumberColGap);
        for (let digitIdx = 0; digitIdx < studentNumberDigitLabels.length; digitIdx++) {
          const bubbleY = gridTopY + (digitIdx * studentNumberRowGap);
          const digitLabel = studentNumberDigitLabels[digitIdx];
          doc.setLineWidth(0.4);
          // draw bubble
          doc.circle(columnX, bubbleY, studentNumberBubbleR, 'S');
          doc.setFont('times', 'normal');
          doc.setFontSize(9);
          // center the digit inside the bubble (slightly lower to visually center)
          doc.text(digitLabel, columnX, bubbleY + 5, { align: 'center' });
          studentIdBubbles.push([columnX, bubbleY, studentNumberBubbleR, pos, digitIdx]);
        }
      }

      const sexBubbleR = 3.6;
      const sexRowY = sectionTopY + 28;
      const maleX = splitX + 18;
      const femaleX = splitX + 58;
      doc.setFont('times', 'normal');
      doc.setFontSize(6);
      doc.circle(maleX, sexRowY, sexBubbleR, 'S');
      doc.text('M', maleX, sexRowY + 1.3, { align: 'center' });
      doc.text('MALE', maleX + 7, sexRowY + 1.5, { align: 'left' });
      doc.circle(femaleX, sexRowY, sexBubbleR, 'S');
      doc.text('F', femaleX, sexRowY + 1.3, { align: 'center' });
      doc.text('FEMALE', femaleX + 7, sexRowY + 1.5, { align: 'left' });
      studentIdBubbles.push([maleX, sexRowY, sexBubbleR, 0, 0]);
      studentIdBubbles.push([femaleX, sexRowY, sexBubbleR, 0, 1]);

      y = sectionBottomY + 8;
      doc.setFont('times', 'normal');
      doc.setFontSize(defaultFontSize);
      y += 4;
      const wrapped = doc.splitTextToSize(testDirectionsText, contentWidth - 0);
      // Render directions double-spaced (standard school paper)
      const lineHeight = doc.getTextDimensions('Test').h || defaultFontSize + 1;
      const spacing = lineHeight * 1.6;
      wrapped.forEach((line) => {
        doc.text(line, contentX, y, { maxWidth: contentWidth });
        y += spacing;
      });
      const textHeight = wrapped.length * spacing;
      y += directionsGap;
      
      return { 
        y, 
        studentIdBubbles: studentIdBubbles
      };
    }

    function renderBorder(doc) {
      doc.setLineWidth(2);
      doc.rect(pageMargin, pageMargin, pageWidth - 2 * pageMargin, pageHeight - 2 * pageMargin);
    }

    function renderAnswerGrid(doc, y, startNum, endNum) {
      const col1Start = startNum;
      const col1End = Math.min(startNum + itemsPerColumn - 1, endNum);
      const col2Start = col1End + 1;
      const col2End = endNum;
      const colWidth = (contentWidth - 24) / 2; 
      const colX = [contentX + 12, contentX + 12 + colWidth];
      let maxY = y;
      const numberWidth = 18;
      const gap = 12; // larger horizontal gap between number and bubbles
      const groupWidth = numberWidth + gap + numChoices * colW;
      const groupOffset = (colWidth - groupWidth) / 2;
      
      [
        [col1Start, col1End, colX[0]],
        [col2Start, col2End, colX[1]]
      ].forEach(([from, to, x]) => {
        if (from <= to) {
          for (let cidx = 0; cidx < numChoices; cidx++) {
            doc.setFont('times', 'bold');
            doc.setFontSize(10);
            doc.text(choiceLabels[cidx], x + groupOffset + numberWidth + gap + cidx * colW, y - 6, { align: 'center' });
          }
        }
        for (let i = from; i <= to; i++) {
          const yRow = y + (i - from) * rowH;
          const rowBubbleY = yRow + Math.round(rowH * 0.5);
          const rowLabelY = yRow + Math.round(rowH * 0.72);
          doc.setFont('times', 'normal');
          doc.setFontSize(11);
          doc.text(`${i}.`, x + groupOffset, rowLabelY, { align: 'left' });
          for (let cidx = 0; cidx < numChoices; cidx++) {
            doc.setLineWidth(1);
            doc.circle(x + groupOffset + numberWidth + gap + cidx * colW, rowBubbleY, bubbleR, 'S');
            // option letter placeholder (not filled here)
          }
          maxY = Math.max(maxY, yRow + rowH);
        }
      });
      return maxY + gridBottomGap;
    }

    let page = 0;
    let itemNum = 1;
    let gridStartY = null;
    let studentIdBubbles = null;
    const gridLayoutParams = {
      itemsPerColumn,
      colWidth: (pageWidth - 120) / 2,
      colX: [60, 60 + (pageWidth - 120) / 2],
      rowH,
      colW,
      bubbleR,
      numberWidth,
      gap,
      groupOffset: ((pageWidth - 120) / 2 - (numberWidth + gap + numChoices * colW)) / 2,
      gridStartY: null, 
      numItems,
      numChoices
    };
    while (itemNum <= numItems) {
      if (page > 0) doc.addPage();
      renderBorder(doc);
      const headerResult = renderHeaderAndDirections(doc, yStart);
      let y = headerResult.y;
      if (studentIdBubbles === null) studentIdBubbles = headerResult.studentIdBubbles;
      if (gridStartY === null) gridStartY = y; 
      if (gridLayoutParams.gridStartY === null) gridLayoutParams.gridStartY = y;
      if (y + rowH + gridBottomGap > pageHeight - pageMargin) {
        doc.addPage();
        renderBorder(doc);
        const headerResult2 = renderHeaderAndDirections(doc, yStart);
        y = headerResult2.y;
      }
      let pageEnd = Math.min(itemNum + maxItemsPerPage - 1, numItems);
      let gridHeight = (Math.min(pageEnd, itemNum + itemsPerColumn - 1) - itemNum + 1) * rowH;
      if (pageEnd > itemNum + itemsPerColumn - 1) {
        gridHeight = Math.max(gridHeight, (pageEnd - (itemNum + itemsPerColumn) + 1) * rowH);
      }
      if (y + gridHeight + gridBottomGap > pageHeight - pageMargin) {
        doc.addPage();
        renderBorder(doc);
        const headerResult3 = renderHeaderAndDirections(doc, yStart);
        y = headerResult3.y;
      }
      const yAfterGrid = renderAnswerGrid(doc, y, itemNum, pageEnd);
      itemNum = pageEnd + 1;
      page++;
    }
    setSheets(sheets => sheets.map(s => s.id === selectedSheetId ? { ...s, form: { ...s.form, gridStartY, gridLayoutParams, studentIdBubbles } } : s));
    const selectedSheet = sheets.find(s => s.id === selectedSheetId);
    let filename = selectedSheet?.name && selectedSheet.name.trim() ? selectedSheet.name.trim().replace(/[^a-zA-Z0-9-_ ]/g, '').replace(/\s+/g, '_') + '.pdf' : 'answer-sheet.pdf';
    
    if (!filename || filename === '.pdf') {
      throw new Error('Invalid filename. Please check the sheet name.');
    }
    
    // Try to use the reliable save method with blob fallback
    if (doc.save && typeof doc.save === 'function') {
      doc.save(filename);
    } else {
      // Fallback: use blob download method
      const pdfBlob = doc.output('blob');
      const url = URL.createObjectURL(pdfBlob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    }
    } catch (err) {
      throw err;
    }
  };

  const handleNewAnswerSheet = (e) => {
    if (e) e.preventDefault();
    const base = 'Answer Sheet ';
    let maxNum = 0;
    sheets.forEach(s => {
      const match = s.name.match(/^Answer Sheet (\d+)$/);
      if (match) {
        maxNum = Math.max(maxNum, parseInt(match[1], 10));
      }
    });
    const newNum = maxNum + 1;
    const newSheet = {
      id: Date.now().toString(),
      name: `${base}${newNum}`,
      form: {
        examType: '',
        academicTerm: '',
        subjectName: '',
        sex: '',
        testDirections: '',
        numItems: '',
        numChoices: '',
      }
    };
    setSheets([...sheets, newSheet]);
    setSelectedSheetId(newSheet.id);
    setSheetGeneratedState(false);
    setEditingName(false);
    setShowExamDropdown(false);
    setShowChoicesDropdown(false);
    setActiveTab('generate');
  };

  const handleEditSheetName = (id, newName) => {
    setSheets(sheets.map(s => s.id === id ? { ...s, name: newName } : s));
  };

  const handleDeleteSheet = (id) => {
    removeAnswerKey(id);
    removeScanResults(id).catch((error) => {
      console.error('Failed to remove scan results for deleted sheet:', error);
    });
    removeUploads(id);
    removeTestDirectionsHeight(id);
    removeSheetGenerated(id);
    removeMasterlistSection(id);
    const idx = sheets.findIndex(s => s.id === id);
    const newSheets = sheets.filter(s => s.id !== id);
    setSheets(newSheets);
    if (id === selectedSheetId) {
      if (newSheets.length === 0) {
        setSelectedSheetId(null);
        setSheetGeneratedState(false);
      } else {
        const nextIdx = idx < newSheets.length ? idx : newSheets.length - 1;
        const newSelectedId = newSheets[nextIdx].id;
        setSelectedSheetId(newSelectedId);
        setSheetGeneratedState(getSheetGenerated(newSelectedId));
      }
    }
  };

  const handleMasterlistFileChange = (e) => {
    const picked = e.target.files?.[0];
    if (!picked) return;

    const validTypes = ['text/csv', 'application/vnd.ms-excel'];
    const hasCsvName = picked.name.toLowerCase().endsWith('.csv');
    if (!hasCsvName && !validTypes.includes(picked.type)) {
      setMasterlistFile(null);
      setMasterlistMessage('Please select a CSV file.');
      return;
    }

    setMasterlistFile(picked);
    setMasterlistMessage('');
  };

  const handleMasterlistUpload = async () => {
    const section = masterlistSection.trim().toUpperCase();
    if (!section) {
      setMasterlistMessage('Please enter a section before uploading.');
      return;
    }
    if (!masterlistFile) {
      setMasterlistMessage('Please choose a CSV file first.');
      return;
    }

    setIsMasterlistUploading(true);
    setMasterlistMessage('Uploading masterlist...');
    try {
      const formData = new FormData();
      formData.append('section', section);
      formData.append('file', masterlistFile);

      const res = await fetch(`${apiUrl}/masterlist/upload`, {
        method: 'POST',
        body: formData,
      });

      const payload = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(payload.error || 'Masterlist upload failed.');
      }

      setMasterlistSection(selectedSheetId, section);
      setMasterlistSectionState(section);
      setMasterlistMessage(`Uploaded ${payload.student_count || 0} students for section ${payload.section || section}.`);
      setMasterlistFile(null);
      if (masterlistFileInputRef.current) {
        masterlistFileInputRef.current.value = '';
      }
      fetchMasterlistSummary();
    } catch (err) {
      setMasterlistMessage(`Upload failed: ${err.message}`);
    } finally {
      setIsMasterlistUploading(false);
    }
  };

  if (sheets.length === 0) {
    return (
      <div className={styles['generate-sheet-outer']}>
        <div className={styles['generate-sheet-container']}>
          <Sidebar
            title="Dashboard"
            sheets={sheets}
            selectedSheetId={selectedSheetId}
            onSelectSheet={setSelectedSheetId}
            onEditSheetName={handleEditSheetName}
            onDeleteSheet={handleDeleteSheet}
            onNewSheet={handleNewAnswerSheet}
          />
          <main className={styles['generate-sheet-content']}>
            <div className={styles['generate-empty-state']}>
              <div className={styles['generate-empty-state__text']}>
                No sheets. Click <b>+ New Answer Sheet</b> to create one.
              </div>
            </div>
          </main>
        </div>
      </div>
    );
  }

  return (
    <Layout 
      title={sheets.find(s => s.id === selectedSheetId)?.name}
      sidebar={
        <Sidebar
          title="Dashboard"
          sheets={sheets}
          selectedSheetId={selectedSheetId}
          onSelectSheet={setSelectedSheetId}
          onEditSheetName={handleEditSheetName}
          onDeleteSheet={handleDeleteSheet}
          onNewSheet={handleNewAnswerSheet}
        />
      }
      navbar={
        <Navbar
          tabs={NAV_TABS}
          activeTab={activeTab}
          onTabChange={(tab) => {
            if (sheetGenerated || tab === 'generate') {
              setActiveTab(tab);
            }
          }}
          disabledTabs={!sheetGenerated ? ['answer', 'upload', 'results'] : []}
        />
      }
    >
      <div className={styles['generate-sheet-content']}>
        <div className={styles['generate-sheet-scrollable']}>
          {activeTab === 'generate' && (
            <div className={styles['page-content-top']}>
              <form className={styles['generate-sheet-form']} autoComplete="off" onSubmit={handleFormSubmit}>
                <div className={styles['generate-sheet-row']}>
                  <div className={styles['generate-sheet-col']}>
                    <label htmlFor="examType">Exam Type <span className={styles['required']}>*</span></label>
                    <div className={styles['custom-select-container']} ref={examDropdownRef}>
                      <input
                        className={`${styles['input']} ${styles['custom-select-input']}`}
                        id="examType"
                        name="examType"
                        type="text"
                        value={sheets.find(s => s.id === selectedSheetId)?.form.examType || ''}
                        onChange={handleFormChange}
                        autoComplete="off"
                        onClick={() => setShowExamDropdown(true)}
                        required
                      />
                      <button type="button" className={styles['custom-select-arrow']} onClick={() => setShowExamDropdown((v) => !v)}>
                        <svg width="16" height="16" viewBox="0 0 20 20" fill="none">
                          <path stroke="#6b7280" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M6 8l4 4 4-4"/>
                        </svg>
                      </button>
                      {showExamDropdown && (
                        <div className={styles['custom-select-dropdown']}>
                          {examOptions.map((option) => (
                            <div key={option} className={styles['custom-select-option']} onClick={() => handleExamTypeSelect(option)}>
                              {option}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                </div>
                  <div className={styles['generate-sheet-col']}>
                  <label htmlFor="academicTerm">Academic Term</label>
                  <input
                      className={styles['input']}
                    id="academicTerm"
                    name="academicTerm"
                    type="text"
                    value={sheets.find(s => s.id === selectedSheetId)?.form.academicTerm || ''}
                    onChange={handleFormChange}
                      autoComplete="off"
                  />
                </div>
              </div>
                <div className={styles['generate-sheet-row']}>
                  <div className={styles['generate-sheet-col']} style={{ width: '100%' }}>
                    <label htmlFor="subjectName">Subject Name <span className={styles['required']}>*</span></label>
                <input
                      className={styles['input']}
                  id="subjectName"
                  name="subjectName"
                  type="text"
                  value={sheets.find(s => s.id === selectedSheetId)?.form.subjectName || ''}
                  onChange={handleFormChange}
                      autoComplete="off"
                    required
                  />
                </div>
                </div>
                <div className={styles['form-group']}>
                  <label>Display</label>
                  <div className={styles['generate-sheet-row']}>
                    <div className={styles['generate-sheet-col']}>
                      <input className={styles['input']} type="text" placeholder="Name:" disabled />
                    </div>
                    <div className={styles['generate-sheet-col']}>
                      <input className={styles['input']} type="text" placeholder="Date:" disabled />
                    </div>
                  </div>
                  <div className={styles['generate-sheet-row']}>
                    <div className={styles['generate-sheet-col']}>
                      <input className={styles['input']} type="text" placeholder="Course/Section:" disabled />
                    </div>
                    <div className={styles['generate-sheet-col']}>
                      <input className={styles['input']} type="text" placeholder="Score:" disabled />
                    </div>
                  </div>
                  <div className={styles['generate-sheet-row']}>
                    <div className={styles['generate-sheet-col']}>
                      <input className={styles['input']} type="text" placeholder="Sex: MALE / FEMALE" disabled />
                    </div>
                    <div className={styles['generate-sheet-col']}>
                      <input className={styles['input']} type="text" placeholder="" disabled />
                    </div>
                  </div>
                </div>
                <div className={styles['masterlist-panel']}>
                  <div className={styles['masterlist-panel-header']}>
                    <div>
                      <div className={styles['masterlist-title']}>Masterlist Autocorrect</div>
                      <div className={styles['masterlist-subtitle']}>Upload a section CSV so scanned names are corrected to your class list.</div>
                    </div>
                  </div>
                  <div className={styles['generate-sheet-row']}>
                    <div className={styles['generate-sheet-col']}>
                      <label htmlFor="masterlistSection">Section <span className={styles['required']}>*</span></label>
                      <input
                        className={styles['input']}
                        id="masterlistSection"
                        type="text"
                        placeholder="e.g. Y4-420"
                        value={masterlistSection}
                        onChange={(e) => setMasterlistSectionState(e.target.value)}
                        autoComplete="off"
                      />
                    </div>
                    <div className={styles['generate-sheet-col']}>
                      <label htmlFor="masterlistFile">Masterlist CSV <span className={styles['required']}>*</span></label>
                      <input
                        ref={masterlistFileInputRef}
                        className={styles['input']}
                        id="masterlistFile"
                        type="file"
                        accept=".csv,text/csv"
                        onChange={handleMasterlistFileChange}
                      />
                    </div>
                  </div>
                  <div className={styles['masterlist-actions']}>
                    <button
                      type="button"
                      className={styles['masterlist-upload-btn']}
                      onClick={handleMasterlistUpload}
                      disabled={isMasterlistUploading}
                    >
                      {isMasterlistUploading ? 'Uploading...' : 'Upload Masterlist'}
                    </button>
                    {masterlistMessage && <span className={styles['masterlist-message']}>{masterlistMessage}</span>}
                  </div>
                  {masterlistSummary.length > 0 && (
                    <div className={styles['masterlist-summary']}>
                      <div className={styles['masterlist-summary-title']}>Uploaded Sections</div>
                      <div className={styles['masterlist-summary-list']}>
                        {masterlistSummary.map((entry) => (
                          <span key={entry.section} className={styles['masterlist-chip']}>
                            {entry.section} ({entry.student_count})
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
                <div className={styles['form-group']}>
                  <label htmlFor="testDirections">Test Directions <span className={styles['required']}>*</span></label>
                <textarea
                    className={styles['input']}
                  id="testDirections"
                  name="testDirections"
                  rows={2}
                    onInput={handleTextareaResize}
                    onChange={handleFormChange}
                  value={sheets.find(s => s.id === selectedSheetId)?.form.testDirections || ''}
                    autoComplete="off"
                    style={{overflow: 'hidden', resize: 'none'}}
                    ref={testDirectionsRef}
                    required
                  />
                </div>
                <div className={styles['generate-sheet-row']}>
                  <div className={styles['generate-sheet-col']}>
                    <label htmlFor="numItems">Number of Items <span className={styles['required']}>*</span></label>
                  <input
                      className={styles['input']}
                    id="numItems"
                    name="numItems"
                    type="number"
                    min="1"
                    max="300"
                    value={sheets.find(s => s.id === selectedSheetId)?.form.numItems || ''}
                    onChange={handleFormChange}
                      autoComplete="off"
                    required
                  />
                </div>
                  <div className={styles['generate-sheet-col']}>
                    <label htmlFor="numChoices">Number of Choices <span className={styles['required']}>*</span></label>
                    <div className={styles['custom-select-container']} ref={choicesDropdownRef}>
                      <input
                        className={`${styles['input']} ${styles['custom-select-input']}`}
                        id="numChoices"
                        name="numChoices"
                        type="text"
                        value={(() => {
                          if (!sheets.find(s => s.id === selectedSheetId)?.form.numChoices) return '';
                          const labels = ['A','B','C','D','E','F'].slice(0, Number(sheets.find(s => s.id === selectedSheetId)?.form.numChoices));
                          return labels.length ? `${sheets.find(s => s.id === selectedSheetId)?.form.numChoices} (${labels.join(', ')})` : sheets.find(s => s.id === selectedSheetId)?.form.numChoices;
                        })()}
                        onChange={() => {}}
                        readOnly
                        onClick={handleChoicesDropdownToggle}
                        style={{ cursor: 'pointer' }}
                        autoComplete="off"
                        required
                      />
                      <button type="button" className={styles['custom-select-arrow']} onClick={handleChoicesDropdownToggle}>
                        <svg width="16" height="16" viewBox="0 0 20 20" fill="none">
                          <path stroke="#6b7280" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M6 8l4 4 4-4"/>
                        </svg>
                      </button>
                      {showChoicesDropdown && (
                        <div className={styles['customSelectDropdownUp']}>
                          {numChoicesOptions.map((option) => (
                            <div key={option} className={styles['custom-select-option']} onClick={() => handleNumChoicesSelect(option)}>
                              {option}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
                <div className={styles['generate-sheet-btn-row']}>
                  {pdfGenerationStatus && (
                    <div style={{ color: '#28a745', fontWeight: '500', marginRight: '16px', display: 'flex', alignItems: 'center' }}>
                      ✓ {pdfGenerationStatus}
                    </div>
                  )}
                  {pdfGenerationError && (
                    <div style={{ color: '#dc3545', fontWeight: '500', marginRight: '16px', display: 'flex', alignItems: 'center' }}>
                      ✕ {pdfGenerationError}
                    </div>
                  )}
                  <button className={styles['generate-sheet-create-btn']} type="submit">
                    Generate Answer Sheet
                  </button>
                </div>
              </form>
            </div>
          )}
          {activeTab === 'answer' && (
            <AnswerKey sheetId={selectedSheetId} examData={sheets.find(s => s.id === selectedSheetId)?.form} />
          )}
          {activeTab === 'upload' && (
            <UploadSheets sheetId={selectedSheetId} onSeeResults={() => setActiveTab('results')} />
          )}
          {activeTab === 'results' && (
            <Results sheetId={selectedSheetId} sheetName={sheets.find(s => s.id === selectedSheetId)?.name || 'results'} />
          )}
        </div>
      </div>
    </Layout>
  );
}

export default GenerateSheet; 