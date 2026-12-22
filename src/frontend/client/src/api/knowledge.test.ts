import request from "~/api/request";
import {
    getDepartmentSpacesApi,
    getJoinedSpacesApi,
    getMineSpacesApi,
    getSpaceInfoApi,
    searchSpaceChildrenApi,
} from "~/api/knowledge";

jest.mock("~/api/request", () => ({
    __esModule: true,
    default: {
        get: jest.fn(),
    },
}));

const mockedRequest = request as jest.Mocked<typeof request>;

function spacePayload(spaceKind?: string) {
    return {
        status_code: 200,
        status_message: "success",
        data: [
            {
                id: 7,
                name: "space-7",
                auth_type: "private",
                space_kind: spaceKind,
            },
        ],
    };
}

describe("knowledge space list entry mapping", () => {
    it("marks department entries without backend department metadata", async () => {
        mockedRequest.get.mockResolvedValueOnce(spacePayload());

        const spaces = await getDepartmentSpacesApi({ order_by: "update_time" });

        expect(spaces).toHaveLength(1);
        expect(spaces[0].spaceKind).toBe("department");
        expect(spaces[0].departmentId).toBeUndefined();
        expect(spaces[0].departmentName).toBeUndefined();
        expect(mockedRequest.get).toHaveBeenCalledWith(
            "/api/v1/knowledge/space/department",
            { params: { order_by: "update_time" } },
        );
    });

    it("keeps mine and joined entries normal regardless of raw defaults", async () => {
        mockedRequest.get
            .mockResolvedValueOnce(spacePayload("department"))
            .mockResolvedValueOnce(spacePayload());

        const mine = await getMineSpacesApi();
        const joined = await getJoinedSpacesApi();

        expect(mine[0].spaceKind).toBe("normal");
        expect(joined[0].spaceKind).toBe("normal");
    });

    it("preserves the signed creator avatar in space details", async () => {
        jest.replaceProperty(__APP_ENV__, "BASE_URL", "/workspace");
        const picture = "/object/bisheng/avatar/7/display.png?signature=a%2Bb";
        mockedRequest.get.mockResolvedValueOnce({ data: { id: 4, user_name: "Alice", avatar: picture } });

        await expect(getSpaceInfoApi("4")).resolves.toMatchObject({
            creator: "Alice",
            creatorAvatar: `/workspace${picture}`,
        });
    });
});

it("keeps root, unavailable and legacy search paths distinct across pages", async () => {
    const paths = [[{ id: 2, name: "Reports" }], [], null, [{ id: 3 }], undefined];
    mockedRequest.get.mockResolvedValueOnce({ data: {
        data: paths.map((parent_path, id) => ({ id, name: "Budget", parent_path, file_level_path: "/2" })),
        has_more: true,
    } });

    const result = await searchSpaceChildrenApi({ space_id: "5", page: 2, include_path: true });
    expect(mockedRequest.get).toHaveBeenLastCalledWith("/api/v1/knowledge/space/5/search",
        expect.objectContaining({ params: expect.objectContaining({ include_path: true, page: 2 }) }));
    expect(result.has_more).toBe(true);
    expect(result.data.map(row => row.parentPath)).toEqual([
        [{ id: "2", name: "Reports" }], [], null, null, undefined,
    ]);
});
