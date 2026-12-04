import unittest

import fitz

from pdf_blocks import extract_pdf_blocks
from rewrite_sections import group_blocks


class PdfProjectBoundariesTest(unittest.TestCase):
    def test_project_sections_are_split_into_page_scoped_slices(self):
        with fitz.open() as doc:
            first = doc.new_page()
            first.insert_text((40, 60), "项目经历", fontname="china-s")
            first.insert_text((40, 82), "First Project", fontname="hebo")
            first.insert_text((440, 82), "2025-10 - Present", fontname="hebo")
            first.insert_text((40, 100), "First role")
            first.insert_text((40, 116), "First result")
            second = doc.new_page()
            second.insert_text((40, 60), "First continuation")
            second.insert_text((40, 82), "Second Project", fontname="hebo")
            second.insert_text((440, 82), "2026-06 - 2026-08", fontname="hebo")
            second.insert_text((40, 100), "Second role")
            second.insert_text((40, 116), "Second result")
            groups = group_blocks(extract_pdf_blocks(doc[0], 1) + extract_pdf_blocks(doc[1], 2))
        self.assertEqual(len(groups), 3)
        first_slice, continuation, second_project = groups
        self.assertEqual(first_slice["page"], 1)
        self.assertEqual(continuation["page"], 2)
        self.assertEqual(second_project["page"], 2)
        self.assertEqual(first_slice["text"], "First role\nFirst result")
        self.assertEqual(continuation["text"], "First continuation")
        self.assertEqual(second_project["text"], "Second role\nSecond result")
        for section in groups:
            self.assertLessEqual(len({region["page"] for region in section["regions"]}), 1)
            self.assertTrue(all(anchor.startswith(f"page:{section['page']}:") for anchor in section["anchors"]))
        self.assertEqual(continuation["parent_id"], first_slice["logical_id"])

    def test_employment_continuation_is_a_separate_page_slice(self):
        with fitz.open() as doc:
            first = doc.new_page()
            first.insert_text((40, 50), "工作经历", fontname="china-s")
            first.insert_text((40, 80), "First Employer   2020-01 - 2021-04")
            first.insert_text((40, 100), "First result")
            first.insert_text((40, 130), "Second Employer")
            first.insert_text((440, 130), "2021-05 - 2024-06")
            first.insert_text((40, 150), "Second result")
            second = doc.new_page()
            second.insert_text((40, 50), "Second result continued")
            second.insert_text((40, 80), "Third Employer", fontname="hebo")
            second.insert_text((440, 98), "2024.07至今", fontname="china-s")
            second.insert_text((40, 120), "Third result")
            groups = group_blocks(extract_pdf_blocks(doc[0], 1) + extract_pdf_blocks(doc[1], 2))
        self.assertEqual(len(groups), 4)
        self.assertEqual(groups[0]["page"], 1)
        self.assertEqual(groups[1]["page"], 1)
        self.assertEqual(groups[2]["page"], 2)
        self.assertEqual(groups[3]["page"], 2)
        self.assertEqual(groups[1]["text"], "Second result")
        self.assertEqual(groups[2]["text"], "Second result continued")
        self.assertEqual(groups[2]["parent_id"], groups[1]["logical_id"])
        self.assertEqual(groups[3]["text"], "Third result")

    def test_multiple_regions_remain_disjoint_and_page_local(self):
        blocks = [
            {"anchor": "page:1:line:1", "page": 1, "bbox": [10, 10, 80, 20], "text": "项目经历"},
            {"anchor": "page:1:line:2", "page": 1, "bbox": [10, 40, 80, 50], "text": "First result"},
            {"anchor": "page:1:line:3", "page": 1, "bbox": [10, 90, 80, 100], "text": "Second result"},
            {"anchor": "page:2:line:1", "page": 2, "bbox": [10, 5, 80, 15], "text": "Continuation"},
        ]
        groups = group_blocks(blocks)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["page"], 1)
        self.assertEqual(len(groups[0]["regions"]), 3)
        self.assertEqual(groups[1]["page"], 2)
        self.assertEqual(len(groups[1]["regions"]), 1)


    def test_business_chunks_aggregate_cross_page_project_without_cross_page_regions(self):
        from rewrite_sections import build_business_chunks
        blocks = [
            {"anchor": "page:1:line:1", "text": "项目经历", "page": 1, "bbox": [10, 10, 80, 20]},
            {"anchor": "page:1:line:2", "text": "项目：智能训练平台", "page": 1, "bbox": [10, 30, 180, 42]},
            {"anchor": "page:1:line:3", "text": "建设训练任务编排能力", "page": 1, "bbox": [10, 50, 180, 62]},
            {"anchor": "page:2:line:1", "text": "完善资源调度与实验追踪", "page": 2, "bbox": [10, 30, 180, 42]},
            {"anchor": "page:2:line:2", "text": "项目：湖仓数据平台", "page": 2, "bbox": [10, 60, 180, 72]},
            {"anchor": "page:2:line:3", "text": "建设批流一体开发平台", "page": 2, "bbox": [10, 80, 180, 92]},
        ]
        chunks = build_business_chunks(group_blocks(blocks))
        self.assertEqual(len(chunks), 2)
        first = next(item for item in chunks if item["title"] == "项目：智能训练平台")
        self.assertEqual(first["source_pages"], [1, 2])
        self.assertIn("建设训练任务编排能力", first["content"])
        self.assertIn("完善资源调度与实验追踪", first["content"])
        self.assertEqual([segment["page"] for segment in first["segments"]], [1, 2])
        self.assertTrue(all(
            all(region["page"] == segment["page"] for region in segment["regions"])
            for segment in first["segments"]
        ))

    def test_same_employer_multiple_roles_are_one_company_chunk(self):
        from rewrite_sections import build_business_chunks
        slices = [
            {
                "id": "section:page:1:line:2", "logical_id": "section:page:1:line:2",
                "slice_id": "role:one:page:1", "kind": "工作经历",
                "title": "澄海数智科技｜研发经理 2018.03—2020.06",
                "page": 1, "text": "负责三个研发小组", "anchors": ["page:1:line:3"],
                "regions": [{"page": 1, "bbox": [10, 30, 200, 42]}], "confirmed": True
            },
            {
                "id": "section:page:2:line:2", "logical_id": "section:page:2:line:2",
                "slice_id": "role:two:page:2", "kind": "工作经历",
                "title": "澄海数智科技｜高级研发经理 2020.07—2022.12",
                "page": 2, "text": "负责四个研发小组", "anchors": ["page:2:line:3"],
                "regions": [{"page": 2, "bbox": [10, 30, 200, 42]}], "confirmed": True
            },
            {
                "id": "section:page:2:line:4", "logical_id": "section:page:2:line:4",
                "slice_id": "role:three:page:2", "kind": "工作经历",
                "title": "另一家企业｜技术总监 2023.01—至今",
                "page": 2, "text": "负责平台研发", "anchors": ["page:2:line:5"],
                "regions": [{"page": 2, "bbox": [10, 80, 200, 92]}], "confirmed": True
            }
        ]
        chunks = build_business_chunks(slices)
        self.assertEqual(len(chunks), 2)
        employer = next(item for item in chunks if item["title"] == "澄海数智科技")
        self.assertEqual(employer["source_pages"], [1, 2])
        self.assertEqual(len(employer["segments"]), 2)
        self.assertIn("负责三个研发小组", employer["content"])
        self.assertIn("负责四个研发小组", employer["content"])
        self.assertTrue(all(
            all(region["page"] == segment["page"] for region in segment["regions"])
            for segment in employer["segments"]
        ))

    def test_education_rows_form_one_business_unit_per_complete_record(self):
        from rewrite_sections import build_business_chunks
        blocks = [
            {"anchor": "page:1:line:1", "page": 1, "bbox": [10, 10, 180, 22], "text": "教育经历"},
            {"anchor": "page:1:line:2", "page": 1, "bbox": [10, 35, 400, 48],
             "text": "北京理工大学 本科 计算机科学与技术 2018-2022"},
            {"anchor": "page:1:line:3", "page": 1, "bbox": [10, 65, 400, 78],
             "text": "上海交通大学 硕士 软件工程 2022-2025"},
            {"anchor": "page:1:line:4", "page": 1, "bbox": [10, 95, 180, 107], "text": "个人优势"},
            {"anchor": "page:1:line:5", "page": 1, "bbox": [10, 120, 400, 133], "text": "熟悉 Python 与分布式系统"},
        ]
        chunks = build_business_chunks(group_blocks(blocks))
        education = [item for item in chunks if item["section"] == "学历经历"]
        self.assertEqual(len(education), 2)
        self.assertIn("北京理工大学", education[0]["content"])
        self.assertIn("上海交通大学", education[1]["content"])
        self.assertEqual(len([item for item in chunks if item["section"] == "个人优势"]), 1)

    def test_education_entries_are_preserved_as_complete_chunks(self):
        from rewrite_sections import build_business_chunks, group_blocks
        blocks = [
            {"anchor": "page:1:line:1", "page": 1, "bbox": [10, 10, 180, 22], "text": "教育经历"},
            {"anchor": "page:1:line:2", "page": 1, "bbox": [10, 35, 400, 48],
             "text": "北京理工大学 本科 计算机科学与技术 2018-2022"},
            {"anchor": "page:1:line:3", "page": 1, "bbox": [10, 65, 400, 78],
             "text": "上海交通大学 硕士 软件工程 2022-2025"},
        ]
        chunks = build_business_chunks(group_blocks(blocks))
        education = [item for item in chunks if item["section"] == "学历经历"]
        self.assertEqual(len(education), 2)
        self.assertIn("北京理工大学", education[0]["content"])
        self.assertIn("上海交通大学", education[1]["content"])

